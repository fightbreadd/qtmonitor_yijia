import json
import time
import os
import logging
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QPushButton, QScrollArea, QFrame)
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from widgets.stock_card import StockCard
from widgets.buy_panel import BuyPanel

_TEST_CODES  = {"000001", "600000"}
_STREAM_TTL  = 10    # 与 My_Front _CACHE_TTL_MS=10s 对齐
_COLD_COUNT  = 3000  # 冷启动回溯条目数（约覆盖近 1~2 分钟的 tick）

# 给左侧单独配一个日志文件，方便无控制台时排错
_LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs')
os.makedirs(_LOG_DIR, exist_ok=True)
_lpanel_logger = logging.getLogger('qtmonitor.left_panel')
if not _lpanel_logger.handlers:
    _h = logging.FileHandler(os.path.join(_LOG_DIR, 'left_panel.log'), encoding='utf-8')
    _h.setFormatter(logging.Formatter('%(asctime)s | %(message)s'))
    _lpanel_logger.addHandler(_h)
    _lpanel_logger.setLevel(logging.INFO)


class _CancelWorker(QThread):  # 每 2s 查 MongoDB userorder，更新左侧卡片的挂单用户和剩手数据
    refreshed = pyqtSignal(dict, dict)

    def __init__(self, mongo_ust, mongo_fi, stocks, parent=None):
        super().__init__(parent)
        self._mongo_ust = mongo_ust
        self._mongo_fi  = mongo_fi
        self._stocks    = stocks
        self._client    = mongo_ust.database.client

    def run(self):
        while not self.isInterruptionRequested():
            # 健康检查与自动重连
            try:
                self._client.admin.command('ping')
            except Exception:
                try:
                    from data.connection_pool import get_mongo
                    self._client = get_mongo()
                    self._mongo_ust = self._client["UST_Cloud"]
                    self._mongo_fi  = self._client["Front_Info"]
                except Exception as e:
                    print(f"[warn] CancelWorker reconnect failed: {e}")
                    self.msleep(5000)
                    continue
            try:
                ust = self._mongo_ust
                fi  = self._mongo_fi

                accounts = {d["account_id"]: d["account_name"]
                            for d in ust["accountinfo"].find(
                                {}, {"account_id": 1, "account_name": 1, "_id": 0})}
                custom_users = {d["acc_id"]: d["name"]
                                for d in fi["CustomList"].find(
                                    {}, {"acc_id": 1, "name": 1, "_id": 0})
                                if "acc_id" in d}

                def _acct_name(aid):
                    return accounts.get(aid) or custom_users.get(aid) or f"账号{aid}"

                asset_map = {d["account_id"]: d for d in ust["userasset"].find()}

                from collections import defaultdict
                orders_by_code = defaultdict(list)
                # 在 Python 中过滤 cancelable，兼容 bool/int/str 多种存储类型
                for o in ust["userorder"].find({"side": 1}):
                    code = o.get("code", "")
                    if not code or code in _TEST_CODES:
                        continue
                    cancelable = o.get("cancelable", False)
                    # 排除明确的假值（False, 0, "0", "false", "" 等）
                    if not cancelable or str(cancelable).lower() in ("false", "0", ""):
                        continue
                    orders_by_code[code].append(o)

                result = {}
                for code, code_orders in orders_by_code.items():
                    info   = self._stocks.get(code, {})
                    market = info.get("market", 2)
                    uplimit = info.get("uplimit_pr", 0.0)
                    remain = sum(o.get("residual_vol", 0) for o in code_orders)
                    unique_accts = {o["account_id"] for o in code_orders}
                    fund = sum(asset_map.get(aid, {}).get("useable_amt", 0)
                               for aid in unique_accts)

                    acct_remain = {}
                    for o in code_orders:
                        aid = o["account_id"]
                        acct_remain[aid] = acct_remain.get(aid, 0) + o.get("residual_vol", 0)
                    parts = [f"{_acct_name(aid)}:[{vol // 100}]"
                             for aid, vol in acct_remain.items()]
                    usr_label = "用户: " + "  ".join(parts)

                    buy_ord_count = sum(o.get("vol", 0) for o in code_orders)
                    usr_vols        = set()
                    usr_vols_detail = {}
                    for o in code_orders:
                        v   = o.get("residual_vol", 0)
                        aid = o.get("account_id")
                        if v:
                            hand = int(v / 100)
                            usr_vols.add(hand)
                            name = _acct_name(aid)
                            usr_vols_detail.setdefault(name, [])
                            if hand not in usr_vols_detail[name]:
                                usr_vols_detail[name].append(hand)
                    prefix = "SH" if market == 1 else "SZ"
                    # 如果本地 stream 缓存里已有该 code 的 snap，一并带给卡片
                    from data.live_data import get_stream_cache
                    cached_vol50 = (get_stream_cache("SZticksnap", code)
                                    or get_stream_cache("SHticksnap", code))

                    # 新增：检查可撤订单中是否存在委托价格等于涨停价的订单
                    order_prices = {o.get("price", 0.0) for o in code_orders if o.get("price", 0.0) > 0}
                    has_limit_order = any(abs(p - uplimit) < 1e-6 for p in order_prices) if uplimit > 0 and order_prices else False

                    result[code] = {
                        "full_key":          f"{prefix}{code}",
                        "name":              info.get("name", code),
                        "uplimit":           info.get("uplimit_pr", 0.0),
                        "canceloff":         False,
                        "List50":            cached_vol50 or [],
                        "usr_label":         usr_label,
                        "fund":              fund,
                        "remain":            remain,
                        "highlight_indices": [],
                        "stock_type":        info.get("code_type", 0),
                        "buy_ord_count":     buy_ord_count,
                        "buy_ord_amount":    0.0,
                        "threshold":         0.0,
                        "usr_vols":          list(usr_vols),
                        "usr_vols_detail":   usr_vols_detail,
                        "acc_ids":           list(unique_accts),
                        "has_limit_order":   has_limit_order,
                    }

                self.refreshed.emit(result, {})
                log_msg = f"[CancelWorker] 刷新到 {len(result)} 个 code"
                print(log_msg)
                _lpanel_logger.info(log_msg)
            except Exception as e:
                err_msg = f"[CancelWorker] 异常: {e}"
                print(err_msg)
                _lpanel_logger.error(err_msg)
            self.msleep(2000)


class _StreamWorker(QThread):  # 每 100ms xread Redis tick stream，驱动五十档量能矩阵实时刷新
    snap_update   = pyqtSignal(str, list)
    stream_update = pyqtSignal(str, list)
    new_code      = pyqtSignal(str, list, list)

    def __init__(self, redis_client, stream_ids: dict, stocks: dict,
                 seen_codes: set, parent=None):
        super().__init__(parent)
        self._r          = redis_client
        self._stream_ids = dict(stream_ids)
        self._stocks     = stocks
        # 与 LeftPanel 共享 seen_codes，冷启动已记录的不再重复 new_code
        self._seen_codes = seen_codes

    def run(self):
        snap_keys   = ("SZticksnap", "SHticksnap")
        stream_keys = ("SZtickstream",)

        while not self.isInterruptionRequested():
            # 健康检查与自动重连
            try:
                self._r.ping()
            except Exception:
                try:
                    from data.connection_pool import get_redis
                    self._r = get_redis()
                except Exception as e:
                    print(f"[warn] StreamWorker reconnect failed: {e}")
                    self.msleep(5000)
                    continue
            for stream_key in snap_keys:
                try:
                    entries = self._r.xread(
                        {stream_key: self._stream_ids[stream_key]}, count=200)
                    if not entries:
                        continue
                    for _stream, msgs in entries:
                        for entry_id, fields in msgs:
                            self._stream_ids[stream_key] = entry_id
                            msg  = json.loads(fields.get("message", "{}"))
                            code = msg.get("code", "")
                            if not code or code in _TEST_CODES:
                                continue
                            vols = msg.get("vol_list", [])
                            from data.live_data import update_stream_cache
                            update_stream_cache(stream_key, code, vols)
                            self.snap_update.emit(code, vols)
                            if code not in self._seen_codes:
                                self._seen_codes.add(code)
                                info   = self._stocks.get(code, {})
                                market = info.get("market", 2)
                                prefix = "SH" if market == 1 else "SZ"
                                self.new_code.emit(f"{prefix}{code}", vols, [])
                except Exception:
                    pass

            for stream_key in stream_keys:
                try:
                    entries = self._r.xread(
                        {stream_key: self._stream_ids[stream_key]}, count=200)
                    if not entries:
                        continue
                    for _stream, msgs in entries:
                        for entry_id, fields in msgs:
                            self._stream_ids[stream_key] = entry_id
                            msg  = json.loads(fields.get("message", "{}"))
                            code = msg.get("code", "")
                            if not code or code in _TEST_CODES:
                                continue
                            qx_list = msg.get("vol_list", [])
                            from data.live_data import update_stream_cache
                            update_stream_cache(stream_key, code, qx_list)
                            self.stream_update.emit(code, qx_list)
                            if code not in self._seen_codes:
                                self._seen_codes.add(code)
                                info   = self._stocks.get(code, {})
                                market = info.get("market", 2)
                                prefix = "SH" if market == 1 else "SZ"
                                self.new_code.emit(f"{prefix}{code}", [], qx_list)
                except Exception:
                    pass

            self.msleep(100)


class LeftPanel(QWidget):
    _ws_tick   = pyqtSignal(dict)
    _ws_orders = pyqtSignal(dict)

    def __init__(self, user_info: dict, ord_msg_inline: dict, parent=None, ws_client=None):
        super().__init__(parent)
        self.user_info      = user_info
        self.ord_msg_inline = ord_msg_inline
        self.ws_client      = ws_client
        self._active_tab    = "cancel"
        self._card_map      = {}
        self._stream_ids    = {
            "SZticksnap":   "0-0",
            "SHticksnap":   "0-0",
            "SZtickstream": "0-0",
        }
        self._stocks      = {}
        self._cancel_vlay = None
        self._snap_ts:   dict = {}   # code -> last snap epoch (float)
        self._stream_ts: dict = {}   # code -> last stream epoch (float)
        # 与 _StreamWorker 共享，冷启动时预填，避免重复 new_code
        self._seen_codes: set = set()
        # 记录卡片无用户数据的起始时间，超过 _STREAM_TTL 后隐藏
        self._no_user_since: dict = {}
        # 已经因无用户数据被隐藏过期的 code，除非有新订单否则不再显示
        self._expired_codes: set = set()

        self._ws_tick.connect(self._on_ws_tick)
        self._ws_orders.connect(self._on_ws_orders)

        self._build()
        self._connect_workers()

    # ── 冷启动历史扫描 ──────────────────────────────────────────────────────

    def _cold_start_cards(self, r):
        """
        启动时回溯最近 _COLD_COUNT 条 snap 历史，为近期出现的所有 code 建卡。
        对齐 My_Front 长期运行服务器已有内存缓存的行为：
          - 数据新鲜（<TTL）→ 卡片立即可见
          - 数据陈旧（>TTL）→ 卡片创建后很快被 _expire_no_user_cards 隐藏
        """
        for stream_key in ("SZticksnap", "SHticksnap"):
            try:
                # 取最近 N 条，xrevrange 从新到旧，code 第一次出现即为最新数据
                seen_in_stream: dict = {}   # code -> (vols, ts_epoch)
                for entry_id, fields in r.xrevrange(stream_key, count=_COLD_COUNT):
                    msg  = json.loads(fields.get("message", "{}"))
                    code = msg.get("code", "")
                    if not code or code in _TEST_CODES:
                        continue
                    if code not in seen_in_stream:
                        ts_epoch = int(entry_id.split("-")[0]) / 1000.0
                        vols = msg.get("vol_list", [])
                        seen_in_stream[code] = (vols, ts_epoch)
                        from data.live_data import update_stream_cache
                        update_stream_cache(stream_key, code, vols)

                for code, (vols, ts) in seen_in_stream.items():
                    # 保留两个 stream 中最新的时间戳
                    self._snap_ts[code] = max(self._snap_ts.get(code, 0.0), ts)
                    self._seen_codes.add(code)   # 预标记，避免 StreamWorker 重复 new_code
                    if code not in self._card_map:
                        info   = self._stocks.get(code, {})
                        market = info.get("market", 2)
                        prefix = "SH" if market == 1 else "SZ"
                        self._on_new_code(f"{prefix}{code}", vols, [])

                print(f"[冷启动] {stream_key}: 扫描到 {len(seen_in_stream)} 个 code")
            except Exception as e:
                print(f"[warn] cold_start {stream_key}: {e}")

    # ── workers ────────────────────────────────────────────────────────────

    def _connect_workers(self):
        if self.ws_client:
            # WebSocket 模式：注册回调，不再本地直连 Redis/MongoDB
            self.ws_client.on("tick", self._ws_tick.emit)
            self.ws_client.on("orders", self._ws_orders.emit)

            # 新增：启动时从 Redis 回填 stream 缓存
            # 否则 orders 消息先到时，_has_redis_tick_data 会因为缓存空而过滤掉卡片
            try:
                from data.connection_pool import get_redis
                from data.live_data import prime_stream_cache
                r = get_redis()
                r.ping()
                prime_stream_cache(r, count=_COLD_COUNT)
                print("[OK] LeftPanel WebSocket 模式已回填 stream 缓存")
            except Exception as e:
                print(f"[warn] LeftPanel WebSocket 模式回填缓存失败: {e}")

            self._expire_timer = QTimer(self)
            self._expire_timer.timeout.connect(self._expire_no_user_cards)
            self._expire_timer.start(2000)
            print("[OK] LeftPanel 已注册 WebSocket 回调")
            return

        # 本地直连模式（fallback）
        try:
            from data.connection_pool import get_redis
            r = get_redis()
            r.ping()

            try:
                from data.connection_pool import get_mongo
                mc = get_mongo()
                mongo_ust = mc["UST_Cloud"]
                mongo_fi  = mc["Front_Info"]
                self._stocks = {d["code"]: d for d in mongo_ust["stocklist"].find(
                    {}, {"code": 1, "name": 1, "uplimit_pr": 1, "market": 1,
                         "code_type": 1, "_id": 0})}

                self._cancel_worker = _CancelWorker(mongo_ust, mongo_fi, self._stocks)
                self._cancel_worker.refreshed.connect(self._apply_cancel_refresh)
                self._cancel_worker.start()
            except Exception as me:
                print(f"[warn] left_panel MongoDB 连接失败: {me}")

            # 设置 StreamWorker 起点为当前最新
            for key in list(self._stream_ids):
                entries = r.xrevrange(key, count=1)
                if entries:
                    self._stream_ids[key] = entries[0][0]

            # 启动实时 StreamWorker
            self._stream_worker = _StreamWorker(
                r, self._stream_ids, self._stocks, self._seen_codes)
            self._stream_worker.snap_update.connect(self._on_snap_update)
            self._stream_worker.stream_update.connect(self._on_stream_update)
            self._stream_worker.new_code.connect(self._on_new_code)
            self._stream_worker.start()

            # 过期检查（10s TTL）
            self._expire_timer = QTimer(self)
            self._expire_timer.timeout.connect(self._expire_no_user_cards)
            self._expire_timer.start(2000)

            print("[OK] LeftPanel 后台线程已启动（Redis 流 + 撤单刷新）")
        except Exception as e:
            print(f"[warn] left_panel Redis 连接失败: {e}")

    # ── slots ──────────────────────────────────────────────────────────────

    def _has_redis_tick_data(self, code: str) -> bool:
        """检查 Redis 缓存中是否存在该票的五十档或全息数据。"""
        from data.live_data import get_stream_cache
        return bool(
            get_stream_cache("SZticksnap", code)
            or get_stream_cache("SHticksnap", code)
            or get_stream_cache("SZtickstream", code)
        )

    def _apply_cancel_refresh(self, orders_data: dict, _unused: dict):  # orders_data 只含 cancelable=True 的订单；不在其中则启动10秒倒计时后隐藏
        from data.ctrl import get_status, set_status
        now = time.time()

        for code, new_data in orders_data.items():
            # 有用户数据，清除过期标记和无用户数据倒计时
            self._no_user_since.pop(code, None)
            self._expired_codes.discard(code)

            # 新增过滤：必须同时满足 redis 有五十档/全息数据，且存在委托价等于涨停价的订单才显示卡片
            if not new_data.get("has_limit_order") or not self._has_redis_tick_data(code):
                if code in self._card_map:
                    self._card_map[code].hide()
                continue

            if code in self._card_map:
                self._card_map[code].update_cancelable_data(new_data)
                self._card_map[code].show()
            else:
                # ── 自动重置：票重新出现在撤单界面时，若 Redis 中 status=1 则重置为 0 ──
                st = get_status(code=code, op_type="Cancel_Order")
                if st and st.get('status') == 1:
                    set_status(
                        code=code,
                        status=0, strategy="Cancel_Order", cancel_type=1,
                        action_type='auto_reset',
                        source='cancel_panel'
                    )
                # ─────────────────────────────────────────────────────────────────
                full_key = new_data.pop("full_key", f"SZ{code}")
                card = StockCard(full_key, new_data)
                self._card_map[code] = card
                if self._cancel_vlay:
                    self._cancel_vlay.insertWidget(self._cancel_vlay.count() - 1, card)

        for code, card in self._card_map.items():
            if code in orders_data:
                continue
            # 已经过期隐藏的卡片不再重复处理，保持隐藏
            if code in self._expired_codes:
                continue

            # 没有用户数据：开始/继续倒计时
            if code not in self._no_user_since:
                self._no_user_since[code] = now

            # 超过10秒就隐藏并标记过期，否则清空用户数据保持显示
            if (now - self._no_user_since[code]) > _STREAM_TTL:
                card.hide()
                self._expired_codes.add(code)
                self._no_user_since.pop(code, None)
            else:
                card.update_cancelable_data(
                    {"usr_vols": set(), "usr_vols_detail": {}, "fund": 0, "remain": 0})
                card.show()

    def _on_snap_update(self, code: str, vols: list):  # snap 是五十档截面快照；stream 是逐笔列表，两路数据互为补充
        self._snap_ts[code] = time.time()
        if code in self._card_map:
            self._card_map[code].update_snap(vols)

    def _on_stream_update(self, code: str, qx_list: list):
        self._stream_ts[code] = time.time()
        if code in self._card_map:
            self._card_map[code].update_stream(qx_list)

    def _on_new_code(self, full_key: str, list50: list, qx_list: list):
        bare = full_key[2:]
        if bare in self._card_map or bare in self._expired_codes:
            return
        # ── 自动重置：新 code 出现时，若 Redis 中撤单 status=1 则重置为 0 ──
        from data.ctrl import get_status, set_status
        st = get_status(code=bare, op_type="Cancel_Order")
        if st and st.get('status') == 1:
            set_status(
                code=bare,
                status=0, strategy="Cancel_Order", cancel_type=1,
                action_type='auto_reset',
                source='cancel_panel'
            )
        # ─────────────────────────────────────────────────────────────────
        info = self._stocks.get(bare, {})
        data = {
            "name":              info.get("name", bare),
            "uplimit":           info.get("uplimit_pr", 0.0),
            "canceloff":         False,
            "List50":            list50 or qx_list[:50],
            "usr_label":         "",
            "fund":              0,
            "remain":            0,
            "highlight_indices": [],
            "stock_type":        info.get("code_type", 0),
            "buy_ord_count":     0,
            "buy_ord_amount":    0.0,
            "threshold":         0.0,
            "usr_vols":          set(),
            "usr_vols_detail":   {},
        }
        card = StockCard(full_key, data)
        self._card_map[bare] = card
        if self._cancel_vlay:
            self._cancel_vlay.insertWidget(self._cancel_vlay.count() - 1, card)

    def _expire_no_user_cards(self):
        """
        兜底：无用户数据的卡片超过 _STREAM_TTL（10秒）后强制隐藏并标记过期。
        有用户订单的卡片由 _apply_cancel_refresh 维护，此处跳过。
        已标记过期的卡片保持隐藏，除非 _apply_cancel_refresh 发现新订单。
        """
        now = time.time()
        for code, card in self._card_map.items():
            if card._usr_vols_detail or card._usr_vols:
                self._no_user_since.pop(code, None)
                self._expired_codes.discard(code)
                continue
            if code in self._expired_codes:
                continue
            no_user_since = self._no_user_since.get(code, 0)
            if no_user_since and (now - no_user_since) > _STREAM_TTL:
                card.hide()
                self._expired_codes.add(code)
                self._no_user_since.pop(code, None)

    # ── UI ─────────────────────────────────────────────────────────────────

    def _on_ws_tick(self, data):
        """WebSocket tick 消息回调。"""
        code = data.get("code", "")
        vols = data.get("vols", [])
        stream_type = data.get("stream_type", "snap")
        # 同步写入本地缓存，方便后续 load_all / 刷新复用
        if stream_type == "snap":
            cache_key = "SHticksnap" if code.startswith("6") else "SZticksnap"
        else:
            cache_key = "SZtickstream"
        from data.live_data import update_stream_cache
        update_stream_cache(cache_key, code, vols)
        if stream_type == "snap":
            self._on_snap_update(code, vols)
        else:
            self._on_stream_update(code, vols)

    def _on_ws_orders(self, data):
        """WebSocket orders 消息回调。"""
        orders = data.get("orders", {}) if isinstance(data, dict) else data
        self._apply_cancel_refresh(orders, {})

    def manual_refresh(self):
        try:
            from data.connection_pool import get_redis
            r = get_redis()
            r.ping()
            print("[OK] 左侧面板已手动刷新")
        except Exception as e:
            print(f"[warn] 左侧面板手动刷新失败: {e}")

    def daily_reset(self):
        """每日重置：清空买入面板本地状态缓存。"""
        if self.buy_area and hasattr(self.buy_area, 'daily_reset'):
            self.buy_area.daily_reset()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        tab_bar = QWidget()
        tab_bar.setObjectName("titleBar")
        tab_layout = QHBoxLayout(tab_bar)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.setSpacing(0)

        self.btn_cancel = QPushButton("撤单界面")
        self.btn_cancel.setObjectName("tabBtn")
        self.btn_cancel.setProperty("active", "true")
        self.btn_cancel.setFixedHeight(38)

        self.btn_buy = QPushButton("买入界面")
        self.btn_buy.setObjectName("tabBtn")
        self.btn_buy.setProperty("active", "false")
        self.btn_buy.setFixedHeight(38)

        tab_layout.addWidget(self.btn_cancel)
        tab_layout.addWidget(self.btn_buy)
        tab_layout.addStretch()

        self.cancel_area = self._build_cancel_tab()
        self.buy_area    = self._build_buy_tab()
        self.buy_area.setVisible(False)

        root.addWidget(tab_bar)
        root.addWidget(self.cancel_area, 1)
        root.addWidget(self.buy_area, 1)

        self.btn_cancel.clicked.connect(lambda: self._switch("cancel"))
        self.btn_buy.clicked.connect(lambda: self._switch("buy"))

    def _switch(self, tab: str):
        self._active_tab = tab
        is_cancel = (tab == "cancel")
        self.btn_cancel.setProperty("active", "true" if is_cancel else "false")
        self.btn_buy.setProperty("active", "false" if is_cancel else "true")
        self.btn_cancel.style().unpolish(self.btn_cancel)
        self.btn_cancel.style().polish(self.btn_cancel)
        self.btn_buy.style().unpolish(self.btn_buy)
        self.btn_buy.style().polish(self.btn_buy)
        self.cancel_area.setVisible(is_cancel)
        self.buy_area.setVisible(not is_cancel)

    def _build_cancel_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        vlay = QVBoxLayout(container)
        vlay.setContentsMargins(4, 4, 4, 4)
        vlay.setSpacing(6)
        self._cancel_vlay = vlay

        # 启动时不预创建卡片，空白等待实时数据到达后动态创建
        vlay.addStretch()

        scroll.setWidget(container)
        return scroll

    def _build_buy_tab(self) -> QWidget:
        return BuyPanel()

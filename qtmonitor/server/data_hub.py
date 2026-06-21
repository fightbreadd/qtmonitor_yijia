import asyncio
import json
import threading
import time
from collections import defaultdict

from data.db_client import make_redis, make_mongo


_TEST_CODES = {"000001", "600000"}


class DataHub:
    """数据中枢：连接 Redis/MongoDB，向所有 WebSocket 客户端广播数据。"""

    def __init__(self):
        self.clients = set()
        self.lock = threading.Lock()
        self.loop = None

        # 数据库连接
        self.r = make_redis()
        self.mc = make_mongo()

    def set_loop(self, loop):
        self.loop = loop

    def add_client(self, websocket):
        with self.lock:
            self.clients.add(websocket)

    def remove_client(self, websocket):
        with self.lock:
            self.clients.discard(websocket)

    async def _broadcast(self, msg_dict):
        msg = json.dumps(msg_dict)
        dead = set()
        with self.lock:
            clients = list(self.clients)
        for ws in clients:
            try:
                await ws.send(msg)
            except Exception:
                dead.add(ws)
        if dead:
            with self.lock:
                for ws in dead:
                    self.clients.discard(ws)

    def broadcast(self, msg_dict):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self._broadcast(msg_dict), self.loop)

    async def send_init(self, websocket):
        from data.live_data import load_all, prime_stream_cache
        try:
            # 先回填 stream 缓存，保证 load_all 能拿到五十档初始数据
            prime_stream_cache(self.r, count=3000)
            data = load_all()
            await websocket.send(json.dumps({
                "type": "init",
                "user_info": data[0],
                "ord_msg_inline": data[1],
                "trade_hold": data[2],
                "past_hold": data[3],
                "usr_asset": data[4],
                "buy_ordin": data[5],
                "sell_ordin": data[6],
                "sell_stock": data[7],
            }))
        except Exception as e:
            print(f"[init] failed: {e}")

    def start_workers(self):
        threading.Thread(target=self._stream_worker, daemon=True).start()
        threading.Thread(target=self._cancel_worker, daemon=True).start()
        threading.Thread(target=self._refresh_worker, daemon=True).start()

    # ── StreamWorker：读取 Redis Stream，广播 tick ──────────────────────────
    def _stream_worker(self):
        stream_ids = {"SZticksnap": "0-0", "SHticksnap": "0-0", "SZtickstream": "0-0"}
        for key in list(stream_ids):
            try:
                entries = self.r.xrevrange(key, count=1)
                if entries:
                    stream_ids[key] = entries[0][0]
            except Exception:
                pass

        while True:
            try:
                self.r.ping()
            except Exception:
                self.r = make_redis()
                continue

            for stream_key in ("SZticksnap", "SHticksnap"):
                try:
                    entries = self.r.xread({stream_key: stream_ids[stream_key]}, count=200, block=100)
                    if not entries:
                        continue
                    for _stream, msgs in entries:
                        for entry_id, fields in msgs:
                            stream_ids[stream_key] = entry_id
                            msg = json.loads(fields.get("message", "{}"))
                            code = msg.get("code", "")
                            if not code or code in _TEST_CODES:
                                continue
                            vols = msg.get("vol_list", [])
                            from data.live_data import update_stream_cache
                            update_stream_cache(stream_key, code, vols)
                            self.broadcast({
                                "type": "tick",
                                "code": code,
                                "vols": vols,
                                "stream_type": "snap"
                            })
                except Exception:
                    pass

            for stream_key in ("SZtickstream",):
                try:
                    entries = self.r.xread({stream_key: stream_ids[stream_key]}, count=200, block=100)
                    if not entries:
                        continue
                    for _stream, msgs in entries:
                        for entry_id, fields in msgs:
                            stream_ids[stream_key] = entry_id
                            msg = json.loads(fields.get("message", "{}"))
                            code = msg.get("code", "")
                            if not code or code in _TEST_CODES:
                                continue
                            qx_list = msg.get("vol_list", [])
                            from data.live_data import update_stream_cache
                            update_stream_cache(stream_key, code, qx_list)
                            self.broadcast({
                                "type": "tick",
                                "code": code,
                                "vols": qx_list,
                                "stream_type": "stream"
                            })
                except Exception:
                    pass

    # ── CancelWorker：查询 MongoDB 可撤订单，广播 ──────────────────────────
    def _cancel_worker(self):
        while True:
            try:
                self.mc.admin.command('ping')
            except Exception:
                self.mc = make_mongo()
                continue

            try:
                ust = self.mc["UST_Cloud"]
                fi = self.mc["Front_Info"]

                stocks = {d["code"]: d for d in ust["stocklist"].find(
                    {}, {"code": 1, "name": 1, "uplimit_pr": 1, "market": 1, "code_type": 1, "_id": 0})}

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

                orders_by_code = defaultdict(list)
                for o in ust["userorder"].find(
                        {"side": 1, "cancelable": True},
                        {"code": 1, "account_id": 1, "residual_vol": 1,
                         "vol": 1, "market": 1, "price": 1, "_id": 0}):
                    code = o.get("code", "")
                    if code and code not in _TEST_CODES:
                        orders_by_code[code].append(o)

                result = {}
                for code, code_orders in orders_by_code.items():
                    info = stocks.get(code, {})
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
                    usr_vols = set()
                    usr_vols_detail = {}
                    for o in code_orders:
                        v = o.get("residual_vol", 0)
                        aid = o.get("account_id")
                        if v:
                            hand = int(v / 100)
                            usr_vols.add(hand)
                            name = _acct_name(aid)
                            usr_vols_detail.setdefault(name, [])
                            if hand not in usr_vols_detail[name]:
                                usr_vols_detail[name].append(hand)

                    prefix = "SH" if market == 1 else "SZ"
                    # 如果 stream 缓存里已有该 code 的 snap，一并带给客户端
                    from data.live_data import get_stream_cache
                    cached_vol50 = (get_stream_cache("SZticksnap", code)
                                    or get_stream_cache("SHticksnap", code))

                    # 新增：检查可撤订单中是否存在委托价格等于涨停价的订单
                    order_prices = {o.get("price", 0.0) for o in code_orders if o.get("price", 0.0) > 0}
                    has_limit_order = any(abs(p - uplimit) < 1e-6 for p in order_prices) if uplimit > 0 and order_prices else False

                    result[code] = {
                        "full_key": f"{prefix}{code}",
                        "name": info.get("name", code),
                        "uplimit": info.get("uplimit_pr", 0.0),
                        "canceloff": False,
                        "List50": cached_vol50 or [],
                        "usr_label": usr_label,
                        "fund": fund,
                        "remain": remain,
                        "highlight_indices": [],
                        "stock_type": info.get("code_type", 0),
                        "buy_ord_count": buy_ord_count,
                        "buy_ord_amount": 0.0,
                        "threshold": 0.0,
                        "usr_vols": list(usr_vols),
                        "usr_vols_detail": usr_vols_detail,
                        "acc_ids": list(unique_accts),
                        "has_limit_order": has_limit_order,
                    }

                self.broadcast({"type": "orders", "orders": result})
            except Exception as e:
                print(f"[cancel_worker] error: {e}")

            time.sleep(2)

    # ── RefreshWorker：刷新持仓/资产/委托，广播 ────────────────────────────
    def _refresh_worker(self):
        from data.live_data import refresh_orders
        while True:
            try:
                self.r.ping()
                self.mc["UST_Cloud"].command('ping')
            except Exception:
                self.r = make_redis()
                self.mc = make_mongo()
                continue

            try:
                buy, sell, trade, past, asset = refresh_orders(self.r, self.mc)
                self.broadcast({
                    "type": "refresh",
                    "buy": buy,
                    "sell": sell,
                    "trade": trade,
                    "past": past,
                    "asset": asset,
                })
            except Exception as e:
                print(f"[refresh_worker] error: {e}")

            time.sleep(5)

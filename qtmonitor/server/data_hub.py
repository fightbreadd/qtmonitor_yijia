import asyncio
import json
import threading
import time
from collections import defaultdict

from data.db_client import make_redis, make_mongo


_TEST_CODES = {"000001", "600000"}


def _build_cancel_result(orders_by_code, ctx):
    """由可撤买单原始数据构建 orders 推送视图。

    ctx: {'stocks', 'asset_map', 'acct_name'}。纯函数，按连接过滤后复用，
    保证 usr_label/fund/remain 等聚合值不跨账户泄露。
    """
    from data.live_data import get_stream_cache, get_list50
    stocks    = ctx['stocks']
    asset_map = ctx['asset_map']
    acct_name = ctx['acct_name']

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
        parts = [f"{acct_name(aid)}:[{vol // 100}]"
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
                name = acct_name(aid)
                usr_vols_detail.setdefault(name, [])
                if hand not in usr_vols_detail[name]:
                    usr_vols_detail[name].append(hand)

        prefix = "SH" if market == 1 else "SZ"
        # 五十档优先取本地缓存，缓存没有再查新行情库 List50:{market}:{code}
        cached_vol50 = (get_stream_cache("SZticksnap", code)
                        or get_stream_cache("SHticksnap", code)
                        or get_list50(code, market))

        # 检查可撤订单中是否存在委托价格等于涨停价的订单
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
    return result


def _filter_orders_by_account(orders_by_code, acc_filter):
    """按账户过滤原始可撤订单；过滤后无订单的 code 移除。"""
    allow = {int(a) for a in acc_filter}
    return {code: [o for o in orders if o.get("account_id") in allow]
            for code, orders in orders_by_code.items()
            if any(o.get("account_id") in allow for o in orders)}


class DataHub:
    """数据中枢：连接 Redis/MongoDB，向 WebSocket 客户端广播数据。

    clients 为 {websocket: acc_filter} 映射，仅包含已认证连接；
    acc_filter 为 None 表示 admin（全量，不过滤）。
    """

    def __init__(self):
        self.clients = {}
        self.lock = threading.Lock()
        self.loop = None

        # 数据库连接
        self.r = make_redis()
        self.mc = make_mongo()

    def set_loop(self, loop):
        self.loop = loop

    def add_client(self, websocket, acc_filter=None):
        with self.lock:
            self.clients[websocket] = acc_filter

    def remove_client(self, websocket):
        with self.lock:
            self.clients.pop(websocket, None)

    def _client_snapshot(self):
        with self.lock:
            return list(self.clients.items())

    async def _send(self, ws, msg_dict):
        await ws.send(json.dumps(msg_dict))

    async def _broadcast(self, msg_dict):
        """无账户维度的消息（tick）原样推给全部已认证连接。"""
        msg = json.dumps(msg_dict)
        dead = set()
        for ws, _ in self._client_snapshot():
            try:
                await ws.send(msg)
            except Exception:
                dead.add(ws)
        self._drop_dead(dead)

    def _drop_dead(self, dead):
        if dead:
            with self.lock:
                for ws in dead:
                    self.clients.pop(ws, None)

    def broadcast(self, msg_dict):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self._broadcast(msg_dict), self.loop)

    # ── 按账户过滤的广播（refresh 行列表 / orders 视图）─────────────────
    async def _broadcast_rows(self, msg_type, fields):
        """fields: {字段名: 行列表(含 acc_id)}；按连接 acc_filter 逐行过滤。"""
        from data.live_data import filter_rows
        dead = set()
        for ws, acc_filter in self._client_snapshot():
            msg = dict(fields) if acc_filter is None else {
                k: filter_rows(v, acc_filter) for k, v in fields.items()}
            msg["type"] = msg_type
            try:
                await self._send(ws, msg)
            except Exception:
                dead.add(ws)
        self._drop_dead(dead)

    def broadcast_refresh(self, buy, sell, trade, past, asset):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self._broadcast_rows("refresh", {
                    "buy": buy, "sell": sell, "trade": trade,
                    "past": past, "asset": asset}),
                self.loop)

    async def _broadcast_orders(self, ctx, orders_by_code):
        """可撤订单视图：按连接从原始订单重算，聚合值不跨账户。"""
        dead = set()
        for ws, acc_filter in self._client_snapshot():
            if acc_filter is None:
                result = _build_cancel_result(orders_by_code, ctx)
            else:
                result = _build_cancel_result(
                    _filter_orders_by_account(orders_by_code, acc_filter), ctx)
            try:
                await self._send(ws, {"type": "orders", "orders": result})
            except Exception:
                dead.add(ws)
        self._drop_dead(dead)

    def broadcast_orders(self, ctx, orders_by_code):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self._broadcast_orders(ctx, orders_by_code), self.loop)

    async def send_init(self, websocket):
        from data.live_data import load_all, prime_stream_cache
        with self.lock:
            acc_filter = self.clients.get(websocket)
        try:
            # 先回填 List50/QxList 缓存，保证 load_all 能拿到五十档初始数据
            prime_stream_cache()
            data = load_all(acc_filter=acc_filter)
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

    # ── StreamWorker：轮询新行情库 List50/QxList，广播 tick ─────────────────
    def _stream_worker(self):
        from data.live_data import poll_quote_vols, update_stream_cache
        last_ids = {}
        while True:
            try:
                updates = poll_quote_vols(last_ids)
            except Exception as e:
                print(f"[stream_worker] poll error: {e}")
                time.sleep(2)
                continue
            for kind, code, vols in updates:
                if not code or code in _TEST_CODES:
                    continue
                if kind == 'snap':
                    cache_key = 'SHticksnap' if code.startswith('6') else 'SZticksnap'
                else:
                    cache_key = 'SZtickstream'
                update_stream_cache(cache_key, code, vols)
                self.broadcast({
                    "type": "tick",
                    "code": code,
                    "vols": vols,
                    "stream_type": kind,   # 'snap' / 'stream'
                })
            time.sleep(0.5)

    # ── CancelWorker：查询 MongoDB 可撤订单，按连接过滤后广播 ─────────────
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

                from data.live_data import get_stocks, load_assets
                stocks = get_stocks(ust, fi)

                accounts = {d["account_id"]: d["account_name"]
                            for d in ust["accountinfo"].find(
                                {}, {"account_id": 1, "account_name": 1, "_id": 0})}
                custom_users = {d["acc_id"]: d["name"]
                                for d in fi["CustomList"].find(
                                    {}, {"acc_id": 1, "name": 1, "_id": 0})
                                if "acc_id" in d}

                def _acct_name(aid):
                    return accounts.get(aid) or custom_users.get(aid) or f"账号{aid}"

                asset_map = {d["account_id"]: d for d in load_assets(ust)}

                orders_by_code = defaultdict(list)
                # 委托改走 Redis ord2:* 优先 + Mongo 兜底（load_orders），Python 侧过滤 cancelable
                from data.live_data import load_orders
                for o in load_orders(ust, side=1):
                    code = o.get("code", "")
                    if not code or code in _TEST_CODES:
                        continue
                    cancelable = o.get("cancelable", False)
                    if not cancelable or str(cancelable).lower() in ("false", "0", ""):
                        continue
                    orders_by_code[code].append(o)

                ctx = {"stocks": stocks, "asset_map": asset_map,
                       "acct_name": _acct_name}
                self.broadcast_orders(ctx, dict(orders_by_code))
            except Exception as e:
                print(f"[cancel_worker] error: {e}")

            time.sleep(2)

    # ── RefreshWorker：刷新持仓/资产/委托，按连接过滤后广播 ──────────────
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
                self.broadcast_refresh(buy, sell, trade, past, asset)
            except Exception as e:
                print(f"[refresh_worker] error: {e}")

            time.sleep(5)

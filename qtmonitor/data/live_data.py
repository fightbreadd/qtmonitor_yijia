import json
import datetime
from collections import defaultdict
from .db_client import make_redis, make_mongo, make_redis_ctrl, make_redis_quote



_ORDER_STATE = {0: "未知", 1: "已报", 2: "部分成交", 3: "全部成交", 4: "部成部撤", 5: "已撤单", 6: "拒绝"}
_MARKET_CN   = {1: "沪市", 2: "深市"}
_TEST_CODES       = {"000001", "600000"}
_ALLOWED_ASSET_IDS = {3, 22, 23, 24, 30, 96}

# ── 模块级 Stream 缓存 ────────────────────────────────────────────
_STREAM_CACHE = {
    'SZticksnap':   {},   # code -> vol_list (50 ints)

    'SHticksnap':   {},
    'SZtickstream': {},   # code -> QxList
}

# ── 静态表日级缓存（stocklist / accountinfo / CustomList）────────
_STATIC = {
    'stocks':       None,
    'accounts':     None,
    'custom_users': None,
    'date':         None,
}


def daily_reset_cache():
    """清空内存中的日级缓存和 stream 缓存，强制下次重新加载。"""
    _STATIC['date'] = None
    _STATIC['stocks'] = None
    _STATIC['accounts'] = None
    _STATIC['custom_users'] = None
    for stream in _STREAM_CACHE:
        _STREAM_CACHE[stream].clear()
    print('[daily_reset] 内存缓存已清空')


def update_stream_cache(stream_key: str, code: str, vol_list: list):
    """把 Redis Stream 读到的数据写入模块级缓存，供 load_all 初始加载使用。"""
    if not code or not vol_list:
        return
    if stream_key not in _STREAM_CACHE:
        return
    _STREAM_CACHE[stream_key][code] = list(vol_list)


def get_stream_cache(stream_key: str, code: str):
    """读取 stream 缓存中的某条数据。"""
    if stream_key not in _STREAM_CACHE:
        return None
    return _STREAM_CACHE[stream_key].get(code)

def prime_stream_cache(r, count: int = 3000):
    """启动/初始连接前，从 Redis Stream 历史消息中回填 _STREAM_CACHE。

    这样 load_all() 在冷启动时也能拿到五十档截面数据，避免 ord_msg_inline 为空。
    """
    _TEST_LOCAL = {"000001", "600000"}
    for stream_key in ('SZticksnap', 'SHticksnap', 'SZtickstream'):
        if stream_key not in _STREAM_CACHE:
            continue
        try:
            # xrevrange 从新到旧遍历；同一个 code 只保留最新一条
            seen: dict = {}
            for entry_id, fields in r.xrevrange(stream_key, count=count):
                msg = json.loads(fields.get("message", "{}"))
                code = msg.get("code", "")
                if not code or code in _TEST_LOCAL:
                    continue
                if code not in seen:
                    seen[code] = msg.get("vol_list", [])
            for code, vols in seen.items():
                if vols:
                    _STREAM_CACHE[stream_key][code] = vols
            print(f'[prime_stream_cache] {stream_key}: 回填 {len(seen)} 个 code')
        except Exception as e:
            print(f'[warn] prime_stream_cache {stream_key}: {e}')



def _usr(name, market):
    return f"{name}({_MARKET_CN.get(market, '')})"


def _last_pr(r, code, market=None):  # r 保留兼容旧签名；最新价改从新行情库 tick:{market}:{code} 读取
    global _QUOTE_R
    try:
        if market is None:
            market = 1 if code.startswith('6') else 2
        raw = _quote_redis().get(f"tick:{market}:{code}")
        return json.loads(raw).get('last_pr', 0.0) if raw else 0.0
    except Exception:
        _QUOTE_R = None  # 连接异常时重置，下次调用重建
        return 0.0


# ── 新行情库连接（10.0.0.5:6370 db=1，懒加载单例）───────────────
_QUOTE_R = None


def _quote_redis():
    global _QUOTE_R
    if _QUOTE_R is None:
        _QUOTE_R = make_redis_quote()
    return _QUOTE_R


def _scan_mget(q, pattern):  # scan + 分批 mget，返回 {key: value}
    result = {}
    cur = 0
    while True:
        cur, keys = q.scan(cur, match=pattern, count=1000)
        if keys:
            for k, v in zip(keys, q.mget(keys)):
                if v is not None:
                    result[k] = v
        if cur == 0:
            break
    return result


def _load_stocks_quote():  # 从新行情库组装股票静态表：stock_static(code/name/market/uplimit/downlimit) + code_type
    q = _quote_redis()
    stocks = {}
    for raw in _scan_mget(q, 'stock_static:*').values():
        try:
            d = json.loads(raw)
        except Exception:
            continue
        code = d.get('code')
        if not code:
            continue
        stocks[code] = {
            'code':        code,
            'name':        d.get('name', code),
            'market':      d.get('market', 2),
            'uplimit_pr':  d.get('uplimit', 0.0),
            'downlimit_pr': d.get('downlimit', 0.0),
            'code_type':   0,
        }
    for k, v in _scan_mget(q, 'code_type:*').items():
        _, mkt, code = k.split(':', 2)
        info = stocks.setdefault(code, {
            'code': code, 'name': code, 'market': int(mkt),
            'uplimit_pr': 0.0, 'downlimit_pr': 0.0, 'code_type': 0,
        })
        try:
            info['code_type'] = int(v)
        except (TypeError, ValueError):
            pass
    return stocks


def _ensure_static(ust, fi):  # 股票静态表改自新行情 Redis（日级缓存）；accountinfo/CustomList 仍走 Mongo
    if _STATIC['date'] == datetime.date.today():
        return
    _STATIC['stocks'] = _load_stocks_quote()
    _STATIC['accounts'] = {d['account_id']: d['account_name']
                           for d in ust['accountinfo'].find(
                               {}, {'account_id': 1, 'account_name': 1, '_id': 0})}
    _STATIC['custom_users'] = {d['acc_id']: d['name']
                               for d in fi['CustomList'].find(
                                   {}, {'acc_id': 1, 'name': 1, '_id': 0})
                               if 'acc_id' in d}
    _STATIC['date'] = datetime.date.today()


def get_stocks(ust, fi):  # 供 data_hub / left_panel 复用日级缓存的股票静态表
    _ensure_static(ust, fi)
    return _STATIC['stocks']


def _build_order_row(d, stocks, acct_name_fn):  # load_all 和 refresh_orders 共用，把 userorder 文档转成 UI dict
    code = d.get('code', '')
    mkt  = d.get('market', 2)
    ts   = d.get('order_time', '')
    if hasattr(ts, 'strftime'):
        ts = ts.strftime('%H:%M:%S')
    elif isinstance(ts, str) and ' ' in ts:
        ts = ts.split(' ')[1][:8]
    return {
        'acc_id':     d.get('account_id'),
        'code':       code,
        'usr':        _usr(acct_name_fn(d.get('account_id')), mkt),
        'codename':   stocks.get(code, {}).get('name', code),
        'notradevol': d.get('residual_vol', 0),
        'total_vol':  d.get('vol', 0),
        'order_time': ts,
        'state':      _ORDER_STATE.get(d.get('order_state', 0), '未知'),
        'price':      d.get('price', 0.0),
        'local_id':   str(d.get('order_id', '')),
        'cancelable': d.get('cancelable', False),
    }


def _load_sell_status(ust):
    status_map = {d['code']: d.get('status', 0)
                  for d in ust['user_sell_task'].find({'status': 1})}
    try:
        r_ctrl = make_redis_ctrl()
        for key in r_ctrl.scan_iter('op:status:*', count=500):
            raw = r_ctrl.get(key)
            if not raw:
                continue
            key_text = key.decode('utf-8') if isinstance(key, bytes) else str(key)
            payload = json.loads(raw)
            if key_text.startswith(('op:status:2:', 'op:status:Auto_Sell:')):
                code = key_text.rsplit(':', 1)[-1]
                if isinstance(payload, dict) and 'status' not in payload:
                    for account, status in payload.items():
                        status_map[(account, code)] = status
                    continue
            if not isinstance(payload, dict) or payload.get('strategy') not in (2, 'Auto_Sell'):
                continue
            code = payload.get('code') or key_text.split(':')[-1].split('_')[-1]
            acc_id = payload.get('acc_id')
            account = payload.get('account') or payload.get('account_name') or payload.get('usr')
            if code and account not in (None, ''):
                status_map[(account, code)] = payload.get('status', 0)
            if code and acc_id not in (None, ''):
                status_map[(acc_id, code)] = payload.get('status', 0)
            elif code:
                status_map[code] = payload.get('status', 0)
    except Exception as e:
        print(f'[warn] load sell status from Redis failed: {e}')
    return status_map


def _status_is_off(status):
    return status in (0, '0', False, None, 'off', 'closed')


def _sell_off(sell_status, acc_id, code, account=None):
    status = sell_status.get((account, code)) if account else None
    if status is None:
        status = sell_status.get((acc_id, code))
    if status is None and acc_id not in (None, ''):
        status = sell_status.get((str(acc_id), code))
    if status is None:
        status = sell_status.get(code, 0)
    return _status_is_off(status)


def _build_positions(ust, r, stocks, sell_status, acct_name_fn, today_buy_codes=None):  # 返回 (trade_hold, past_hold)，两个调用者共用同一套查询逻辑
    if today_buy_codes is None:
        today = datetime.date.today()
        today_buy_codes = set()
        for o in ust['userorder'].find({'side': 1}):
            ts = o.get('order_time')
            is_today = False
            if isinstance(ts, datetime.datetime):
                is_today = (ts.date() == today)
            elif isinstance(ts, str):
                if ' ' in ts:
                    is_today = ts.startswith(str(today))
                else:
                    is_today = True
            if is_today:
                today_buy_codes.add((o.get('account_id'), o.get('code')))

    trade_hold = []
    past_hold = []
    for d in ust['userposition'].find({'$or': [{'cur_vol': {'$gt': 0}}, {'init_vol': {'$gt': 0}}]}):
        code = d['code']
        market = d.get('market', 2)
        last   = _last_pr(r, code, market)
        cur_vol, init_vol = d.get('cur_vol', 0), d.get('init_vol', 0)
        cost_pr, trade_amt = d.get('cost_pr', 0.0), d.get('trade_amt', 0.0)
        last_pr  = last if last else cost_pr
        sold_vol = max(init_vol - cur_vol, 0)
        account_id = d.get('account_id')
        row = {
            'usr':      _usr(acct_name_fn(account_id), market),
            'code':     code,
            'codename': stocks.get(code, {}).get('name', code),
            'sellable': d.get('sellable_vol', 0),
            'curvol':   cur_vol,
            'value':    round(cur_vol * last_pr, 2),
            'cost':     round(cost_pr, 2),
            'profit':   round(cur_vol * (last_pr - cost_pr) + (trade_amt - cost_pr * sold_vol), 2),
            'off':      _sell_off(sell_status, account_id, code, acct_name_fn(account_id)),
        }
        is_today_buy = (account_id, code) in today_buy_codes
        if init_vol == 0 or is_today_buy:
            trade_hold.append(row)
        if init_vol > 0:
            past_hold.append({
                **row,
                'acc_id':    account_id,
                'uplimit':   stocks.get(code, {}).get('uplimit_pr', 0.0),
                'downlimit': stocks.get(code, {}).get('downlimit_pr', 0.0),
                'last_pr':   last_pr,
            })

    return trade_hold, past_hold


def load_all():  # 冷启动时由 main.py 同步调用一次，返回 UI 所需的全量初始数据
    r   = make_redis()
    mc  = make_mongo()
    ust = mc['UST_Cloud']
    fi  = mc['Front_Info']

    _ensure_static(ust, fi)
    stocks       = _STATIC['stocks']
    accounts     = _STATIC['accounts']
    custom_users = _STATIC['custom_users']

    def _acct_name(account_id):
        return accounts.get(account_id) or custom_users.get(account_id) or f"账号{account_id}"

    sell_status = _load_sell_status(ust)

    asset_list = list(ust['userasset'].find())
    asset_map  = {d['account_id']: d for d in asset_list}

    buy_orders_all = list(ust['userorder'].find({'side': 1}))
    orders_by_code: dict = defaultdict(list)
    for o in buy_orders_all:
        orders_by_code[o['code']].append(o)

    ORD_MSG_INLINE = {}
    for code, code_orders in orders_by_code.items():
        if code in _TEST_CODES:
            continue
        vol50 = (_STREAM_CACHE['SZticksnap'].get(code)
                 or _STREAM_CACHE['SHticksnap'].get(code))
        if not vol50:
            continue

        info   = stocks.get(code, {})
        market = info.get('market', 2)

        remain = sum(o.get('residual_vol', 0) for o in code_orders)

        unique_accts = {o['account_id'] for o in code_orders}
        fund = sum(asset_map.get(aid, {}).get('useable_amt', 0)
                   for aid in unique_accts)

        acct_remain: dict = {}
        for o in code_orders:
            aid = o['account_id']
            acct_remain[aid] = acct_remain.get(aid, 0) + o.get('residual_vol', 0)
        parts = [f"{_acct_name(aid)}:[{vol}]" for aid, vol in acct_remain.items()]
        usr_label = "用户: " + "  ".join(parts)

        canceloff = not any(o.get('cancelable', False) for o in code_orders)

        buy_ord_count = sum(o.get('vol', 0) for o in code_orders)

        prefix = 'SH' if market == 1 else 'SZ'
        ORD_MSG_INLINE[f"{prefix}{code}"] = {
            'name':              info.get('name', code),
            'uplimit':           info.get('uplimit_pr', 0.0),
            'canceloff':         canceloff,
            'List50':            vol50,
            'usr_label':         usr_label,
            'fund':              fund,
            'remain':            remain,
            'highlight_indices': [],
            'stock_type':        info.get('code_type', 0),
            'buy_ord_count':     buy_ord_count,
            'buy_ord_amount':    0.0,
            'threshold':         0.0,
        }

    today_buy_codes = set((o.get('account_id'), o.get('code')) for o in buy_orders_all)
    TRADE_HOLD, PAST_HOLD = _build_positions(ust, r, stocks, sell_status, _acct_name, today_buy_codes)

    USR_ASSET = []
    for d in asset_list:
        aid    = d.get('account_id')
        market = d.get('market')
        if aid not in _ALLOWED_ASSET_IDS or market not in (1, 2):
            continue
        name = accounts.get(aid, f'账号{aid}')
        mkt_str = '沪市' if market == 1 else '深市'
        USR_ASSET.append({
            'usr':         f'{name}({mkt_str})',
            'avail_asset': round(d.get('useable_amt', 0) / 10000, 2),
            'avail_fund':  round(d.get('total_amt',   0) / 10000, 2),
        })

    def _orders(side):
        source = buy_orders_all if side == 1 else ust['userorder'].find({'side': side})
        result = [_build_order_row(d, stocks, _acct_name)
                  for d in source
                  if d.get('code', '') not in _TEST_CODES]
        result.sort(key=lambda x: x['order_time'], reverse=True)
        return result

    BUY_ORDIN  = _orders(1)
    SELL_ORDIN = _orders(2)

    sell_tasks = list(ust['user_sell_task'].find({'status': 1}, {'code': 1, '_id': 0}))
    first_sell_code = sell_tasks[0]['code'] if sell_tasks else None
    if first_sell_code:
        info = stocks.get(first_sell_code, {})
        SELL_STOCK = {
            'name':      info.get('name', first_sell_code),
            'code':      first_sell_code,
            'uplimit':   info.get('uplimit_pr', 0.0),
            'downlimit': info.get('downlimit_pr', 0.0),
            'current':   _last_pr(r, first_sell_code) or info.get('uplimit_pr', 0.0),
        }
    else:
        SELL_STOCK = {'name': '无', 'code': '000000', 'uplimit': 0.0, 'downlimit': 0.0, 'current': 0.0}

    total_avail  = sum(d.get('useable_amt', 0) for d in asset_list)
    total_margin = sum(d.get('margin_amt',  0) for d in asset_list)
    total_asset  = sum(d.get('total_amt',   0) for d in asset_list)
    USER_INFO = {
        'username':     next(iter(accounts.values()), '用户'),
        'total_avail':  round(total_avail  / 10000),
        'total_margin': round(total_margin / 10000),
        'total_asset':  round(total_asset  / 10000),
    }

    return (USER_INFO, ORD_MSG_INLINE, TRADE_HOLD, PAST_HOLD,
            USR_ASSET, BUY_ORDIN, SELL_ORDIN, SELL_STOCK)


def refresh_orders(r, mc):  # 每 5s 由 RightPanel 后台线程调用；复用已缓存的静态表，只刷新持仓/委托/资产
    ust = mc['UST_Cloud']
    fi  = mc['Front_Info']

    _ensure_static(ust, fi)
    stocks       = _STATIC['stocks']
    accounts     = _STATIC['accounts']
    custom_users = _STATIC['custom_users']

    def _acct_name(aid):
        return accounts.get(aid) or custom_users.get(aid) or f'账号{aid}'

    asset_list  = list(ust['userasset'].find())
    sell_status = _load_sell_status(ust)

    buy_orders_all = list(ust['userorder'].find({'side': 1}))
    today_buy_codes = set((o.get('account_id'), o.get('code')) for o in buy_orders_all)

    def _orders(side):
        source = buy_orders_all if side == 1 else ust['userorder'].find({'side': side})
        result = [_build_order_row(d, stocks, _acct_name)
                  for d in source
                  if d.get('code', '') not in _TEST_CODES]
        result.sort(key=lambda x: x['order_time'], reverse=True)
        return result

    buy_ordin  = _orders(1)
    sell_ordin = _orders(2)

    trade_hold, past_hold = _build_positions(ust, r, stocks, sell_status, _acct_name, today_buy_codes)

    usr_asset = []
    for d in asset_list:
        aid    = d.get('account_id')
        market = d.get('market')
        if aid not in _ALLOWED_ASSET_IDS or market not in (1, 2):
            continue
        name = accounts.get(aid, f'账号{aid}')
        mkt_str = '沪市' if market == 1 else '深市'
        usr_asset.append({
            'usr':         f'{name}({mkt_str})',
            'avail_asset': round(d.get('useable_amt', 0) / 10000, 2),
            'avail_fund':  round(d.get('total_amt',   0) / 10000, 2),
        })

    return buy_ordin, sell_ordin, trade_hold, past_hold, usr_asset

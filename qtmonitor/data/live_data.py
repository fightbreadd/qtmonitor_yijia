import json
import time
import zlib
import datetime
from collections import defaultdict
from .db_client import make_redis, make_mongo, make_redis_ctrl, make_redis_quote



_ORDER_STATE = {0: "未知", 1: "已报", 2: "部分成交", 3: "全部成交", 4: "部成部撤", 5: "已撤单", 6: "拒绝"}
_MARKET_CN   = {1: "沪市", 2: "深市"}
_TEST_CODES       = {"000001", "600000"}
_ALLOWED_ASSET_IDS = {3, 22, 23, 24, 30, 96}


def _norm_filter(acc_filter):
    """规范化账户过滤集合；None 表示不过滤（admin）。"""
    if acc_filter is None:
        return None
    return {int(a) for a in acc_filter}


def _filter_docs(docs, acc_filter):
    """按 account_id 过滤原始文档列表（acc_filter 为 None 时原样返回）。"""
    allow = _norm_filter(acc_filter)
    if allow is None:
        return docs
    return [d for d in docs if d.get('account_id') in allow]


def filter_rows(rows, acc_filter):
    """按 acc_id 过滤 UI 行列表（acc_filter 为 None 时原样返回）。

    供 server/data_hub 按连接过滤 refresh 推送复用。
    """
    allow = _norm_filter(acc_filter)
    if allow is None:
        return rows
    return [r for r in rows if r.get('acc_id') in allow]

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
    'stocks_ts':    0.0,  # stocks 上次加载时间戳（跨午夜首次加载可能拿到昨日涨跌停价，需定期刷新）
}
_STATIC_STOCKS_TTL = 600  # 秒：stock_static 行情库早盘前才更新，日级缓存会滞昨日涨停价


def daily_reset_cache():
    """清空内存中的日级缓存和 stream 缓存，强制下次重新加载。"""
    _STATIC['date'] = None
    _STATIC['stocks'] = None
    _STATIC['stocks_ts'] = 0.0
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

def prime_stream_cache(r=None, count: int = 3000):  # r/count 保留兼容旧签名；已改从新行情库 List50/QxList 回填
    """启动时回填 _STREAM_CACHE，供 load_all 冷启动时取五十档/全息初始数据。"""
    try:
        n = 0
        for kind, code, vols in poll_quote_vols({}):
            if not code or code in _TEST_CODES:
                continue
            cache_key = ('SHticksnap' if code.startswith('6') else 'SZticksnap') \
                if kind == 'snap' else 'SZtickstream'
            _STREAM_CACHE[cache_key][code] = vols
            n += 1
        print(f'[prime_stream_cache] 已从新行情库回填 {n} 个 code')
    except Exception as e:
        print(f'[warn] prime_stream_cache: {e}')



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


def _read_varint(b, i):
    shift = 0
    res = 0
    while True:
        x = b[i]
        i += 1
        res |= (x & 0x7F) << shift
        if not (x & 0x80):
            break
        shift += 7
    return res, i


def _decode_vol_msg(raw):  # 解 zlib + 解析 protobuf，返回 (code, datatime, vols)；失败返回 None
    try:
        b = zlib.decompress(raw)
    except Exception:
        return None
    code = ''
    datatime = ''
    vols = []
    i = 0
    while i < len(b):
        key, i = _read_varint(b, i)
        fn, wt = key >> 3, key & 7
        if wt == 0:          # varint
            _, i = _read_varint(b, i)
        elif wt == 1:        # fixed64
            i += 8
        elif wt == 5:        # fixed32
            i += 4
        elif wt == 2:        # length-delimited
            ln, i = _read_varint(b, i)
            raw_f = b[i:i + ln]
            i += ln
            if fn == 2:      # code
                code = raw_f.decode('utf-8', 'ignore')
            elif fn == 3:    # datatime
                datatime = raw_f.decode('utf-8', 'ignore')
            elif fn == 9:    # packed varint 数组（五十档/全息量能）
                vals = []
                j = 0
                while j < len(raw_f):
                    v, j = _read_varint(raw_f, j)
                    vals.append(v)
                vols = vals
        else:
            break
    return (code, datatime, vols) if code else None


# ── 新行情库连接（10.0.0.5:6370 db=1，懒加载单例）───────────────
_QUOTE_R = None
_QUOTE_RB = None  # 二进制连接（List50/QxList 为 zlib+protobuf 字节流）


def _quote_redis_bin():
    global _QUOTE_RB
    if _QUOTE_RB is None:
        _QUOTE_RB = make_redis_quote(decode_responses=False)
    return _QUOTE_RB


def _scan_mget_bin(qb, pattern):  # 二进制版 scan + 分批 mget，返回 {key: raw_bytes}
    result = {}
    cur = 0
    while True:
        cur, keys = qb.scan(cur, match=pattern, count=1000)
        if keys:
            for k, v in zip(keys, qb.mget(keys)):
                if v is not None:
                    result[k] = v
        if cur == 0:
            break
    return result


def _vol_key(kind, code, market=None):
    if market is None:
        market = 1 if code.startswith('6') else 2
    return f"{kind}:{market}:{code}"


def get_list50(code, market=None):  # 新行情库五十档：List50:{market}:{code}
    global _QUOTE_RB
    try:
        raw = _quote_redis_bin().get(_vol_key('List50', code, market))
        d = _decode_vol_msg(raw) if raw else None
        return d[2] if d else None
    except Exception:
        _QUOTE_RB = None  # 连接异常时重置，下次调用重建
        return None


def get_qxlist(code, market=None):  # 新行情库全息：QxList:{market}:{code}
    global _QUOTE_RB
    try:
        raw = _quote_redis_bin().get(_vol_key('QxList', code, market))
        d = _decode_vol_msg(raw) if raw else None
        return d[2] if d else None
    except Exception:
        _QUOTE_RB = None
        return None


def poll_quote_vols(last_ids: dict):  # 轮询新行情库 List50:*/QxList:*，返回 [(kind, code, vols)] 仅含 datatime 变化的；last_ids 由调用方持有
    qb = _quote_redis_bin()
    updates = []
    try:
        for pattern, kind in (('List50:*', 'snap'), ('QxList:*', 'stream')):
            for k, raw in _scan_mget_bin(qb, pattern).items():
                d = _decode_vol_msg(raw)
                if not d:
                    continue
                code, datatime, vols = d
                if datatime and last_ids.get(k) == datatime:
                    continue
                last_ids[k] = datatime
                if vols:
                    updates.append((kind, code, vols))
    except Exception:
        global _QUOTE_RB
        _QUOTE_RB = None  # 连接异常时重置，下次调用重建
        raise
    return updates

# tick 存在性检查短缓存：code -> (has_data, ts)，异常时回退到最近一次结果避免卡片闪烁
_TICK_CACHE      = {}
_TICK_CACHE_TTL  = 5


def has_tick_data(code, market=None):  # 检查新行情库是否存在该票的 tick 数据（tick:{market}:{code}）
    global _QUOTE_R
    now = time.time()
    if market is None:
        market = 1 if code.startswith('6') else 2
    try:
        ok = bool(_quote_redis().get(f"tick:{market}:{code}"))
        _TICK_CACHE[code] = (ok, now)
        return ok
    except Exception:
        _QUOTE_R = None  # 连接异常时重置，下次调用重建
        cached = _TICK_CACHE.get(code)
        if cached and now - cached[1] < _TICK_CACHE_TTL:
            return cached[0]
        return False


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


def _ensure_static(ust, fi):  # 股票静态表改自新行情 Redis（定期刷新防滞昨日涨跌停价）；accountinfo/CustomList 仍走 Mongo 日级缓存
    today = datetime.date.today()
    now = time.time()
    if _STATIC['stocks'] is None or now - _STATIC['stocks_ts'] > _STATIC_STOCKS_TTL:
        _STATIC['stocks'] = _load_stocks_quote()
        _STATIC['stocks_ts'] = now
    if _STATIC['date'] == today:
        return
    _STATIC['accounts'] = {d['account_id']: d['account_name']
                           for d in ust['accountinfo'].find(
                               {}, {'account_id': 1, 'account_name': 1, '_id': 0})}
    _STATIC['custom_users'] = {d['acc_id']: d['name']
                               for d in fi['CustomList'].find(
                                   {}, {'acc_id': 1, 'name': 1, '_id': 0})
                               if 'acc_id' in d}
    _STATIC['date'] = today


def get_stocks(ust, fi):  # 供 data_hub / left_panel 复用日级缓存的股票静态表
    _ensure_static(ust, fi)
    return _STATIC['stocks']


_ORD2_INT_FIELDS = ('side', 'market', 'account_id', 'order_id', 'vol',
                    'residual_vol', 'order_state', 'trade_vol', 'send_vol', 'task_id')
_ORD2_FLOAT_FIELDS = ('price', 'trade_amt')


def _ord2_to_doc(h: dict) -> dict:  # Redis ord2 Hash（全字符串）转成与 Mongo userorder 同构的 dict
    d = dict(h)
    for f in _ORD2_INT_FIELDS:
        if f in d:
            try:
                d[f] = int(float(d[f]))
            except (TypeError, ValueError):
                d[f] = 0
    for f in _ORD2_FLOAT_FIELDS:
        if f in d:
            try:
                d[f] = float(d[f])
            except (TypeError, ValueError):
                d[f] = 0.0
    d['cancelable'] = str(d.get('cancelable', '')).lower() == 'true'
    ts = str(d.get('order_time', '') or '')  # 'HHMMSSmmm' → 'HH:MM:SS'
    if ts.isdigit():
        ts = ts.zfill(9)
        d['order_time'] = f'{ts[0:2]}:{ts[2:4]}:{ts[4:6]}'
    return d


def load_orders(ust, side=None):  # 委托：Redis ord2:{market}:{acc_id}:{order_id}(Hash) 优先，Mongo userorder 兜底（与 Web 终端一致）
    merged = {}
    try:
        q = _quote_redis()
        cur, keys = 0, []
        while True:
            cur, ks = q.scan(cur, match='ord2:*', count=1000)
            keys.extend(ks)
            if cur == 0:
                break
        if keys:
            pipe = q.pipeline()
            for k in keys:
                pipe.hgetall(k)
            for h in pipe.execute():
                if not h:
                    continue
                d = _ord2_to_doc(h)
                if side is not None and d.get('side') != side:
                    continue
                merged[(d.get('market'), d.get('account_id'), d.get('order_id'))] = d
    except Exception as e:
        print(f'[warn] load ord2 from Redis failed: {e}')
    query = {'side': side} if side is not None else {}
    for d in ust['userorder'].find(query):
        key = (d.get('market', 2), d.get('account_id'), d.get('order_id'))
        if key not in merged:
            merged[key] = d
    return list(merged.values())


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


def load_positions(ust):  # 持仓：Redis pos2:{market}:{acc_id}:{code} 优先，Mongo userposition 兜底（与 Web 终端一致，字段同名）
    merged = {}
    try:
        for raw in _scan_mget(_quote_redis(), 'pos2:*').values():
            try:
                d = json.loads(raw)
            except Exception:
                continue
            if d.get('cur_vol', 0) > 0 or d.get('init_vol', 0) > 0:
                merged[(d.get('market', 2), d.get('account_id'), d.get('code'))] = d
    except Exception as e:
        print(f'[warn] load pos2 from Redis failed: {e}')
    for d in ust['userposition'].find({'$or': [{'cur_vol': {'$gt': 0}}, {'init_vol': {'$gt': 0}}]}):
        key = (d.get('market', 2), d.get('account_id'), d.get('code'))
        if key not in merged:
            merged[key] = d
    return list(merged.values())


def load_assets(ust):  # 资产：Redis ast2:{market}:{acc_id} 优先，Mongo userasset 兜底（与 Web 终端一致，字段同名）
    merged = {}
    try:
        for raw in _scan_mget(_quote_redis(), 'ast2:*').values():
            try:
                d = json.loads(raw)
            except Exception:
                continue
            merged[(d.get('market'), d.get('account_id'))] = d
    except Exception as e:
        print(f'[warn] load ast2 from Redis failed: {e}')
    for d in ust['userasset'].find():
        key = (d.get('market'), d.get('account_id'))
        if key not in merged:
            merged[key] = d
    return list(merged.values())


def _build_positions(ust, r, stocks, sell_status, acct_name_fn, acc_filter=None):  # 返回 (trade_hold, past_hold)，两个调用者共用同一套查询逻辑
    trade_hold = []
    past_hold = []
    for d in _filter_docs(load_positions(ust), acc_filter):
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
            'acc_id':   account_id,
            'code':     code,
            'codename': stocks.get(code, {}).get('name', code),
            'sellable': d.get('sellable_vol', 0),
            'curvol':   cur_vol,
            'value':    round(cur_vol * last_pr, 2),
            'cost':     round(cost_pr, 2),
            'profit':   round(cur_vol * (last_pr - cost_pr) + (trade_amt - cost_pr * sold_vol), 2),
            'off':      _sell_off(sell_status, account_id, code, acct_name_fn(account_id)),
            'uplimit':  stocks.get(code, {}).get('uplimit_pr', 0.0),
            'downlimit': stocks.get(code, {}).get('downlimit_pr', 0.0),
            'last_pr':  last_pr,
        }
        # T+1 制度下可卖数量只含昨仓，今买数量 = 当前持仓 - 可卖；不依赖委托列表
        today_buy_vol = max(cur_vol - d.get('sellable_vol', 0), 0)
        if today_buy_vol > 0:
            trade_hold.append(row)
        if init_vol > 0:
            past_hold.append(dict(row))

    return trade_hold, past_hold


def load_all(acc_filter=None):  # 冷启动时由 main.py 同步调用一次，返回 UI 所需的全量初始数据；acc_filter 非空时按账户过滤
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

    asset_list = _filter_docs(load_assets(ust), acc_filter)
    asset_map  = {d['account_id']: d for d in asset_list}

    buy_orders_all = _filter_docs(load_orders(ust, side=1), acc_filter)
    orders_by_code: dict = defaultdict(list)
    for o in buy_orders_all:
        orders_by_code[o['code']].append(o)

    ORD_MSG_INLINE = {}
    for code, code_orders in orders_by_code.items():
        if code in _TEST_CODES:
            continue
        vol50 = (_STREAM_CACHE['SZticksnap'].get(code)
                 or _STREAM_CACHE['SHticksnap'].get(code)
                 or get_list50(code))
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

    TRADE_HOLD, PAST_HOLD = _build_positions(ust, r, stocks, sell_status, _acct_name, acc_filter)

    USR_ASSET = []
    for d in asset_list:
        aid    = d.get('account_id')
        market = d.get('market')
        if aid not in _ALLOWED_ASSET_IDS or market not in (1, 2):
            continue
        name = accounts.get(aid, f'账号{aid}')
        mkt_str = '沪市' if market == 1 else '深市'
        USR_ASSET.append({
            'acc_id':      aid,
            'usr':         f'{name}({mkt_str})',
            'avail_asset': round(d.get('useable_amt', 0) / 10000, 2),
            'avail_fund':  round(d.get('total_amt',   0) / 10000, 2),
        })

    def _orders(side):
        source = buy_orders_all if side == 1 else _filter_docs(load_orders(ust, side=2), acc_filter)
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
    # 过滤后取该用户名下第一个账户名作为显示名；admin 保持原行为
    if acc_filter is not None:
        allow = _norm_filter(acc_filter)
        username = next((n for aid, n in accounts.items() if aid in allow), '用户')
    else:
        username = next(iter(accounts.values()), '用户')
    USER_INFO = {
        'username':     username,
        'total_avail':  round(total_avail  / 10000),
        'total_margin': round(total_margin / 10000),
        'total_asset':  round(total_asset  / 10000),
    }

    return (USER_INFO, ORD_MSG_INLINE, TRADE_HOLD, PAST_HOLD,
            USR_ASSET, BUY_ORDIN, SELL_ORDIN, SELL_STOCK)


def refresh_orders(r, mc, acc_filter=None):  # 每 5s 刷新持仓/委托/资产；acc_filter 非空时按账户过滤
    ust = mc['UST_Cloud']
    fi  = mc['Front_Info']

    _ensure_static(ust, fi)
    stocks       = _STATIC['stocks']
    accounts     = _STATIC['accounts']
    custom_users = _STATIC['custom_users']

    def _acct_name(aid):
        return accounts.get(aid) or custom_users.get(aid) or f'账号{aid}'

    asset_list  = _filter_docs(load_assets(ust), acc_filter)
    sell_status = _load_sell_status(ust)

    buy_orders_all = _filter_docs(load_orders(ust, side=1), acc_filter)

    def _orders(side):
        source = buy_orders_all if side == 1 else _filter_docs(load_orders(ust, side=2), acc_filter)
        result = [_build_order_row(d, stocks, _acct_name)
                  for d in source
                  if d.get('code', '') not in _TEST_CODES]
        result.sort(key=lambda x: x['order_time'], reverse=True)
        return result

    buy_ordin  = _orders(1)
    sell_ordin = _orders(2)

    trade_hold, past_hold = _build_positions(ust, r, stocks, sell_status, _acct_name, acc_filter)

    usr_asset = []
    for d in asset_list:
        aid    = d.get('account_id')
        market = d.get('market')
        if aid not in _ALLOWED_ASSET_IDS or market not in (1, 2):
            continue
        name = accounts.get(aid, f'账号{aid}')
        mkt_str = '沪市' if market == 1 else '深市'
        usr_asset.append({
            'acc_id':      aid,
            'usr':         f'{name}({mkt_str})',
            'avail_asset': round(d.get('useable_amt', 0) / 10000, 2),
            'avail_fund':  round(d.get('total_amt',   0) / 10000, 2),
        })

    return buy_ordin, sell_ordin, trade_hold, past_hold, usr_asset

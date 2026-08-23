"""定价买入数据层（手动买入 / 定时定量买入）。

状态存于新行情库 10.0.0.5:6370 db=1：
  - command_status:manual_buy:{code}   卡片状态（status: 1=运行中 2=停止 3=创建态 4=删除态）
  - command_status_manual_buy_codes    活跃股票集合
  - stgconfig:1001:buy 的 priced 字段   策略预设（UI 默认值）

指令经 data.ctrl.send 推送（ctrl:trade:switch + usercommand 双通道）。
协议字段见《交易终端 Redis 交互与指令说明文档》§4.8 / §4.11 / §4.12 / §5。
"""

import json

from data.db_client import make_redis_quote
from data.ctrl import send as _send_ctrl
from data.board_strategy import get_stock_info, ST_RUNNING, ST_STOPPED, ST_CREATED, ST_DELETED

_ACTIVE_SET = 'command_status_manual_buy_codes'

# 策略类型 -> buy_type（指令 type 字段）
BUY_TYPES = {'hand': 1, 'fix_time': 2}

_r = None


def _redis():
    global _r
    if _r is None:
        _r = make_redis_quote()
    return _r


def _reset():
    global _r
    _r = None


# ── 预设 ────────────────────────────────────────────────────────

_DEFAULT_PRESETS = [
    {'id': '1', 'name': '手动买入', 'type': 'hand', 'priceType': 'up_limit',
     'accounts': {}, 'accountChecked': {}},
    {'id': '2', 'name': '定时定量买入', 'type': 'fix_time', 'follow': 1,
     'price': 0.0, 'each_vol': 2000, 'interval_ms': 3000,
     'accounts': {}, 'accountChecked': {}},
]


def load_priced_presets() -> list:
    """读取 stgconfig:1001:buy 的 priced 预设；失败时用硬编码兜底。"""
    try:
        raw = _redis().hget('stgconfig:1001:buy', 'priced')
        if raw:
            data = json.loads(raw)
            presets = data.get('presets') or []
            if presets:
                return presets
    except Exception as e:
        _reset()
        print(f'[warn] load_priced_presets failed: {e}')
    return list(_DEFAULT_PRESETS)


# ── 状态读写 ────────────────────────────────────────────────────

def _status_key(code: str) -> str:
    return f'command_status:manual_buy:{code}'


def _read_entries(r, code: str) -> list:
    raw = r.get(_status_key(code))
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def create_card(code: str, account_ids: list) -> dict:
    """创建/重置策略卡片：指定账户置创建态(3)、清空 params，加入活跃集合。"""
    r = _redis()
    entries = _read_entries(r, code)
    by_acc = {e.get('account_id'): e for e in entries}
    for aid in account_ids:
        by_acc[aid] = {'account_id': aid, 'status': ST_CREATED}
    r.set(_status_key(code), json.dumps(list(by_acc.values()), ensure_ascii=False))
    r.sadd(_ACTIVE_SET, code)
    info = get_stock_info(code)
    print(f'[priced_buy] 创建卡片 {code} 账户={account_ids}')
    return info


def get_all_states() -> dict:
    """读取活跃集合中所有股票的卡片状态：{code: {'entries': [...], 'info': {...}}}。"""
    result = {}
    try:
        r = _redis()
        codes = r.smembers(_ACTIVE_SET)
        for code in codes:
            entries = _read_entries(r, code)
            if not entries:
                continue
            result[code] = {'entries': entries, 'info': get_stock_info(code)}
    except Exception as e:
        _reset()
        print(f'[warn] priced_buy get_all_states failed: {e}')
    return result


def _update_entries(code: str, account_ids: list, status: int, params_map: dict = None):
    """把指定账户置为 status；params_map 非空时写入 params，否则保留原 params。"""
    r = _redis()
    entries = _read_entries(r, code)
    by_acc = {e.get('account_id'): e for e in entries}
    for aid in account_ids:
        e = by_acc.get(aid) or {'account_id': aid}
        e['status'] = status
        if params_map is not None:
            if aid in params_map:
                e['params'] = params_map[aid]
            else:
                e.pop('params', None)
        by_acc[aid] = e
    entries = list(by_acc.values())
    if entries and all(e.get('status') == ST_DELETED for e in entries):
        r.delete(_status_key(code))
        r.srem(_ACTIVE_SET, code)
    else:
        r.set(_status_key(code), json.dumps(entries, ensure_ascii=False))


def delete_card(code: str, account_ids: list = None):
    """删除卡片：置删除态(4)，保留 params；全部删除时清理 key 并移出活跃集合。"""
    r = _redis()
    entries = _read_entries(r, code)
    if account_ids is None:
        account_ids = [e.get('account_id') for e in entries]
    _update_entries(code, account_ids, ST_DELETED)
    print(f'[priced_buy] 删除卡片 {code} 账户={account_ids}')


# ── 参数换算与指令构造 ──────────────────────────────────────────

def amount_to_vol(wan, price: float) -> int:
    """金额(万) ÷ 价格(元) 换算股数，向下取整到百位（对齐 Web 终端 manual_buy_preview）。"""
    try:
        wan = float(wan)
        price = float(price)
    except (TypeError, ValueError):
        return 0
    if price <= 0 or wan <= 0:
        return 0
    return int(wan * 10000 / price / 100) * 100


def preview(code: str, price: float, amount_map: dict) -> dict:
    """预览每个账户的可买入股数：{account_id: vol}。"""
    return {aid: amount_to_vol(wan, price) for aid, wan in amount_map.items()}


def build_manual_buy_command(code: str, name: str, account_id: int,
                             vol: int, price: float) -> dict:
    """手动买入指令（strategy=1, type=1, auto=0, open=1），价格转为分。"""
    return {
        'account_id': account_id,
        'strategy': 1,
        'type': 1,
        'auto': 0,
        'open': 1,
        'code': code,
        'name': name,
        'vol': vol,
        'price': int(round(price * 100)),
    }


def build_fix_time_command(code: str, account_id: int, open_val: int,
                           vol: int, price: float, each_vol: int,
                           interval_ms: int, follow: int) -> dict:
    """定时定量买入指令（strategy=1, type=2, auto=0），价格转为分。"""
    return {
        'account_id': account_id,
        'strategy': 1,
        'type': 2,
        'auto': 0,
        'open': open_val,
        'code': code,
        'vol': vol,
        'price': int(round(price * 100)),
        'each_vol': each_vol,
        'interval_ms': interval_ms,
        'follow': follow,
    }


# ── 执行 ────────────────────────────────────────────────────────

def manual_buy(code: str, name: str, price: float, amount_map: dict,
               push: bool = True) -> list:
    """手动买入：一次性执行，每账户一条指令，不改变卡片运行状态。"""
    commands = []
    for aid, wan in amount_map.items():
        vol = amount_to_vol(wan, price)
        if vol <= 0:
            continue
        cmd = build_manual_buy_command(code, name, aid, vol, price)
        commands.append(cmd)
        if push:
            _send_ctrl(cmd)
    print(f'[priced_buy] 手动买入 {code} 账户={list(amount_map.keys())} push={push}')
    return commands


def start_fix_time(code: str, price: float, each_vol: int, interval_ms: int,
                   follow: int, amount_map: dict, push: bool = True) -> list:
    """启动定时定量买入：置运行态(1)并保存 params，每账户一条 type=2 指令。"""
    params_map = {}
    commands = []
    for aid, wan in amount_map.items():
        vol = amount_to_vol(wan, price)
        if vol <= 0:
            continue
        params_map[aid] = {
            'buy_type': BUY_TYPES['fix_time'],
            'price': price,
            'vol': vol,
            'each_vol': each_vol,
            'interval_ms': interval_ms,
            'follow': follow,
        }
        cmd = build_fix_time_command(code, aid, 1, vol, price,
                                     each_vol, interval_ms, follow)
        commands.append(cmd)
        if push:
            _send_ctrl(cmd)
    if params_map:
        _update_entries(code, list(params_map.keys()), ST_RUNNING, params_map)
    print(f'[priced_buy] 启动定时定量 {code} 账户={list(params_map.keys())} push={push}')
    return commands


def stop_fix_time(code: str, account_ids: list, push: bool = True) -> list:
    """停止定时定量买入（保留 params），发 open=0 指令，置停止态(2)。"""
    r = _redis()
    entries = _read_entries(r, code)
    params_by_acc = {e.get('account_id'): (e.get('params') or {}) for e in entries}
    commands = []
    for aid in account_ids:
        p = params_by_acc.get(aid) or {}
        cmd = build_fix_time_command(
            code, aid, 0,
            p.get('vol', 0), p.get('price', 0.0),
            p.get('each_vol', 0), p.get('interval_ms', 0), p.get('follow', 1))
        commands.append(cmd)
        if push:
            _send_ctrl(cmd)
    _update_entries(code, account_ids, ST_STOPPED)
    print(f'[priced_buy] 停止定时定量 {code} 账户={account_ids} push={push}')
    return commands

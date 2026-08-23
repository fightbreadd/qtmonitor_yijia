"""打板策略数据层。

状态存于新行情库 10.0.0.5:6370 db=1：
  - command_status:auto_buy:{code}   卡片状态（status: 1=运行中 2=停止 3=创建态 4=删除态）
  - command_status_auto_buy_codes    活跃股票集合
  - stg_task:{task_id}               任务快照
  - stgconfig:1001:taskid            task_id 日计数器（{YYYYMMDD}:{n}）
  - stgconfig:1001:buy 的 board 字段  策略预设（UI 默认值）

指令经 data.ctrl.send 推送（ctrl:trade:switch @ 47.107.144.129 db=2）。
协议字段见《交易终端 Redis 交互与指令说明文档》§4.10 / §4.12 / §5。
"""

import json
from datetime import datetime

from data.db_client import make_redis_quote
from data.ctrl import send as _send_ctrl

_USER_ID    = 1001
_ACTIVE_SET = 'command_status_auto_buy_codes'

# 卡片状态
ST_RUNNING = 1   # 运行中
ST_STOPPED = 2   # 已停止
ST_CREATED = 3   # 创建态
ST_DELETED = 4   # 删除态

# 策略类型 -> board_type
BOARD_TYPES = {'buy1_vol': 1, 'sweep_board': 2}

_r = None


def _redis():
    global _r
    if _r is None:
        _r = make_redis_quote()
    return _r


def _reset():
    global _r
    _r = None


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]


# ── 股票信息与预设 ──────────────────────────────────────────────

def _market_of(code: str) -> int:
    return 1 if code.startswith('6') else 2


def get_stock_info(code: str) -> dict:
    """从 stock_static / tick 读取名称、涨停价、最新价、市场。"""
    market = _market_of(code)
    info = {'code': code, 'name': code, 'market': market,
            'uplimit': 0.0, 'last_pr': 0.0}
    try:
        raw = _redis().get(f'stock_static:{market}:{code}')
        if raw:
            d = json.loads(raw)
            info['name'] = d.get('name', code)
            info['uplimit'] = d.get('uplimit', 0.0)
    except Exception as e:
        _reset()
        print(f'[warn] board get_stock_info static failed: {e}')
    try:
        raw = _redis().get(f'tick:{market}:{code}')
        if raw:
            info['last_pr'] = json.loads(raw).get('last_pr', 0.0)
    except Exception as e:
        _reset()
        print(f'[warn] board get_stock_info tick failed: {e}')
    return info


_DEFAULT_PRESETS = [
    {'id': '1', 'name': '买一量', 'type': 'buy1_vol', 'str_vol': 1,
     'accounts': {}, 'accountChecked': {},
     'b1vol_enable': 1, 'b1vol_sec': 180, 'b1vol_wan': 1000,
     'r1r2_enable': 1, 'r1r2_wan': 4, 'r1r2_extreme': 500,
     'b1vol_drop_enable': 1, 'b1vol_drop': 40, 'b1vol_drop_extreme': 500,
     'deal_enable': 1, 'deal_sec': 180,
     'totalvol_enable': 1, 'totalvol_wan': 5000, 'totalvol_sec': 15,
     'bigsell_enable': 0, 'big_sell_sec': 1800, 'big_sell_wan': 500,
     'big_sell_front_wan': 1000, 'big_sell_vol': 99},
    {'id': '2', 'name': '压单扫板', 'type': 'sweep_board', 'str_vol': 10,
     'accounts': {}, 'accountChecked': {},
     'b1vol_enable': 1, 'b1vol_sec': 1200, 'b1vol_wan': 1000,
     'r1r2_enable': 1, 'r1r2_wan': 4.2, 'r1r2_extreme': 500,
     'b1vol_drop_enable': 1, 'b1vol_drop': 40, 'b1vol_drop_extreme': 500,
     'deal_enable': 1, 'deal_sec': 180,
     'totalvol_enable': 1, 'totalvol_wan': 5000, 'totalvol_sec': 15,
     'bigsell_enable': 0, 'big_sell_sec': 1800, 'big_sell_wan': 500,
     'big_sell_front_wan': 1000, 'big_sell_vol': 99},
]


def load_board_presets() -> list:
    """读取 stgconfig:1001:buy 的 board 预设；失败时用硬编码兜底。"""
    try:
        raw = _redis().hget(f'stgconfig:{_USER_ID}:buy', 'board')
        if raw:
            data = json.loads(raw)
            presets = data.get('presets') or []
            if presets:
                return presets
    except Exception as e:
        _reset()
        print(f'[warn] load_board_presets failed: {e}')
    return list(_DEFAULT_PRESETS)


# ── task_id 计数器 ──────────────────────────────────────────────

def next_task_id() -> int:
    """按天自增 stgconfig:1001:taskid（{YYYYMMDD}:{n}），返回 {user_id}{n:05d}。"""
    key = f'stgconfig:{_USER_ID}:taskid'
    today = datetime.now().strftime('%Y%m%d')
    for _ in range(3):
        try:
            pipe = _redis().pipeline()
            pipe.watch(key)
            raw = pipe.get(key)
            n = 0
            if raw:
                try:
                    day, n = raw.split(':', 1)
                    n = int(n) if day == today else 0
                except (ValueError, AttributeError):
                    n = 0
            n += 1
            pipe.multi()
            pipe.set(key, f'{today}:{n}')
            pipe.execute()
            return int(f'{_USER_ID}{n:05d}')
        except Exception as e:
            if e.__class__.__name__ == 'WatchError':
                continue
            _reset()
            print(f'[warn] next_task_id failed: {e}')
            raise
    raise RuntimeError('next_task_id retry exceeded')


# ── 状态读写 ────────────────────────────────────────────────────

def _status_key(code: str) -> str:
    return f'command_status:auto_buy:{code}'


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
    print(f'[board] 创建卡片 {code} 账户={account_ids}')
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
        print(f'[warn] board get_all_states failed: {e}')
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


# ── 参数换算与指令构造 ──────────────────────────────────────────

def wan_to_vol(wan, uplimit: float) -> int:
    """万元按涨停价换算为股数，向下取整到百位。"""
    try:
        wan = float(wan)
    except (TypeError, ValueError):
        return 0
    if uplimit <= 0 or wan <= 0:
        return 0
    return int(wan * 10000 / uplimit / 100) * 100


def build_start_command(code: str, account_id: int, board_type: int,
                        str_vol, buyvol: int, task_id: int, p: dict) -> dict:
    """构造打板策略启动指令（strategy=1, type=1, auto=1, open=1）。

    p 为 UI 收集的撤单参数（万单位字段在此换算为股数）。
    """
    uplimit = p.get('_uplimit', 0.0)
    return {
        'code': code,
        'account_id': account_id,
        'open': 1,
        'strategy': 1,
        'type': 1,
        'auto': 1,
        'board_type': board_type,
        'str_vol': str_vol,
        'buyvol': buyvol,
        'task_id': task_id,
        # 防爆头
        'b1vol_enable': p.get('b1vol_enable', 0),
        'b1vol_sec': p.get('b1vol_sec', 0),
        'b1vol': wan_to_vol(p.get('b1vol_wan'), uplimit),
        # r1r2
        'r1r2_enable': p.get('r1r2_enable', 0),
        'r1r2_wan': p.get('r1r2_wan', 0),
        'r1r2_vol': wan_to_vol(p.get('r1r2_extreme'), uplimit),
        # 买一量下降比例
        'b1vol_drop_enable': p.get('b1vol_drop_enable', 0),
        'b1vol_drop': p.get('b1vol_drop', 0),
        'b1vol_drop_vol': wan_to_vol(p.get('b1vol_drop_extreme'), uplimit),
        # 成交撤单
        'deal_enable': p.get('deal_enable', 0),
        'deal_sec': p.get('deal_sec', 0),
        # 总封单量
        'totalvol_enable': p.get('totalvol_enable', 0),
        'totalvol': wan_to_vol(p.get('totalvol_wan'), uplimit),
        'totalvol_sec': p.get('totalvol_sec', 0),
        # 大额卖单
        'bigsell_enable': p.get('bigsell_enable', 0),
        'bigsell_sec': p.get('big_sell_sec', 0),
        'bigsell_vol': wan_to_vol(p.get('big_sell_wan'), uplimit),
        'bigsell_ahead': wan_to_vol(p.get('big_sell_front_wan'), uplimit),
        'big_sell_vol': p.get('big_sell_vol', 0),
    }


def build_stop_command(code: str, account_id: int, task_id=None) -> dict:
    """构造打板策略停止指令（open=0）。"""
    cmd = {
        'code': code,
        'account_id': account_id,
        'open': 0,
        'strategy': 1,
        'type': 1,
        'auto': 1,
    }
    if task_id:
        cmd['task_id'] = task_id
    return cmd


# ── 启动 / 停止 / 删除 ──────────────────────────────────────────

def start(code: str, strategy_type: str, str_vol, amount_map: dict,
          cancel_params: dict, push: bool = True) -> list:
    """启动打板策略。

    amount_map: {account_id: 金额(万)}；cancel_params: 六组撤单参数（万单位）。
    push=False 时只构造指令不推送（测试用）。返回推送的指令列表。
    """
    info = get_stock_info(code)
    uplimit = info.get('uplimit', 0.0)
    board_type = BOARD_TYPES.get(strategy_type, 1)
    p = dict(cancel_params)
    p['_uplimit'] = uplimit

    r = _redis()
    params_map = {}
    commands = []
    for aid, wan in amount_map.items():
        task_id = next_task_id()
        buyvol = wan_to_vol(wan, uplimit)
        params = {
            'board_type': board_type,
            'str_vol': str_vol,
            'amount_map': {str(aid): wan},
            'task_id': task_id,
        }
        for k in ('b1vol_enable', 'b1vol_sec', 'b1vol_wan',
                  'r1r2_enable', 'r1r2_wan', 'r1r2_extreme',
                  'b1vol_drop_enable', 'b1vol_drop', 'b1vol_drop_extreme',
                  'deal_enable', 'deal_sec',
                  'totalvol_enable', 'totalvol_wan', 'totalvol_sec',
                  'bigsell_enable', 'big_sell_sec', 'big_sell_wan',
                  'big_sell_front_wan', 'big_sell_vol'):
            params[k] = cancel_params.get(k, 0)
        params_map[aid] = params

        # 任务快照
        snapshot = {
            'task_id': task_id,
            'user_id': _USER_ID,
            'code': code,
            'account_id': aid,
            'params': params,
            'create_time': _now(),
        }
        r.set(f'stg_task:{task_id}', json.dumps(snapshot, ensure_ascii=False))

        cmd = build_start_command(code, aid, board_type, str_vol,
                                  buyvol, task_id, p)
        commands.append(cmd)
        if push:
            _send_ctrl(cmd)

    _update_entries(code, list(amount_map.keys()), ST_RUNNING, params_map)
    print(f'[board] 启动 {code} 账户={list(amount_map.keys())} push={push}')
    return commands


def stop(code: str, account_ids: list, push: bool = True) -> list:
    """停止打板策略（保留 params），返回推送的指令列表。"""
    r = _redis()
    entries = _read_entries(r, code)
    task_map = {e.get('account_id'): (e.get('params') or {}).get('task_id')
                for e in entries}
    commands = []
    for aid in account_ids:
        cmd = build_stop_command(code, aid, task_map.get(aid))
        commands.append(cmd)
        if push:
            _send_ctrl(cmd)
    _update_entries(code, account_ids, ST_STOPPED)
    print(f'[board] 停止 {code} 账户={account_ids} push={push}')
    return commands


def delete_card(code: str, account_ids: list = None):
    """删除卡片：置删除态(4)，保留 params；全部删除时清理 key 并移出活跃集合。"""
    r = _redis()
    entries = _read_entries(r, code)
    if account_ids is None:
        account_ids = [e.get('account_id') for e in entries]
    _update_entries(code, account_ids, ST_DELETED)
    print(f'[board] 删除卡片 {code} 账户={account_ids}')


# ── 已报单自动清理（对齐 Web 终端 §4.12.4 mark_strategy_ordered）─────────

def mark_ordered(code: str):
    """标记策略已报单：直接删除状态 key 并移出活跃集合。幂等，重复调用无影响。"""
    try:
        r = _redis()
        r.delete(_status_key(code))
        r.srem(_ACTIVE_SET, code)
        print(f'[board] 已报单清理 {code}')
    except Exception as e:
        _reset()
        print(f'[warn] mark_ordered failed: {e}')


# ── 策略参数查询与编辑（对齐 Web 终端 §4.9.1，strategy=4, type=1）──────────

# 允许编辑的撤单参数字段（stg_task params 内的万单位原值）
_CANCEL_PARAM_KEYS = (
    'b1vol_enable', 'b1vol_sec', 'b1vol_wan',
    'r1r2_enable', 'r1r2_wan', 'r1r2_extreme',
    'b1vol_drop_enable', 'b1vol_drop', 'b1vol_drop_extreme',
    'deal_enable', 'deal_sec',
    'totalvol_enable', 'totalvol_wan', 'totalvol_sec',
    'bigsell_enable', 'big_sell_sec', 'big_sell_wan',
    'big_sell_front_wan', 'big_sell_vol',
)


def get_running_task(code: str):
    """从 command_status:auto_buy:{code} 找运行中(status=1)且 task_id>0 的条目。

    返回 (account_id, task_id, params)；无则返回 None。异常时返回 None。
    """
    try:
        r = _redis()
        for e in _read_entries(r, code):
            params = e.get('params') or {}
            task_id = params.get('task_id') or 0
            if e.get('status') == ST_RUNNING and task_id:
                return e.get('account_id'), task_id, params
    except Exception as e:
        _reset()
        print(f'[warn] get_running_task failed: {e}')
    return None


def get_task_params(task_id: int) -> dict:
    """读取 stg_task:{task_id} 任务快照（校验 user_id），无则返回空 dict。"""
    try:
        raw = _redis().get(f'stg_task:{task_id}')
        if not raw:
            return {}
        d = json.loads(raw)
        if d.get('user_id') != _USER_ID:
            print(f'[warn] get_task_params user_id 不匹配: {task_id}')
            return {}
        return d
    except Exception as e:
        _reset()
        print(f'[warn] get_task_params failed: {e}')
        return {}


def update_task_params(code: str, task_id: int, params: dict, push: bool = True) -> dict:
    """更新撤单参数：更新 stg_task 快照 + 同步 command_status:auto_buy params，
    并推送 strategy=4, type=1, auto=1 的参数更新指令（每共享 task_id 账户一条）。

    params 为撤单参数（万单位原值，同 _CANCEL_PARAM_KEYS）；返回推送的指令列表。
    """
    r = _redis()
    snapshot = get_task_params(task_id)
    if not snapshot:
        raise ValueError(f'stg_task:{task_id} 不存在或不属于当前用户')

    # 1. 仅更新撤单参数字段，保留买入参数不变
    task_params = snapshot.get('params') or {}
    for k in _CANCEL_PARAM_KEYS:
        if k in params:
            task_params[k] = params[k]
    snapshot['params'] = task_params
    r.set(f'stg_task:{task_id}', json.dumps(snapshot, ensure_ascii=False))

    # 2. 同步 command_status:auto_buy:{code} 中共享该 task_id 的账户 params
    entries = _read_entries(r, code)
    changed = False
    account_ids = []
    for e in entries:
        p = e.get('params') or {}
        if p.get('task_id') == task_id:
            for k in _CANCEL_PARAM_KEYS:
                if k in params:
                    p[k] = params[k]
            e['params'] = p
            account_ids.append(e.get('account_id'))
            changed = True
    if changed:
        r.set(_status_key(code), json.dumps(entries, ensure_ascii=False))

    # 3. 推送参数更新指令（strategy=4, type=1, auto=1），携带合并后的完整参数，
    #    万单位换算为股数（避免未传入的字段被默认值 0 覆盖下游配置）
    uplimit = get_stock_info(code).get('uplimit', 0.0)
    p = dict(task_params)
    p['_uplimit'] = uplimit
    base = build_start_command(
        code, 0, p.get('board_type', task_params.get('board_type', 1)),
        task_params.get('str_vol', 0), 0, task_id, p)
    base.pop('buyvol', None)
    base['strategy'] = 4
    commands = []
    for aid in account_ids:
        cmd = dict(base)
        cmd['account_id'] = aid
        commands.append(cmd)
        if push:
            _send_ctrl(cmd)
    print(f'[board] 更新策略参数 {code} task_id={task_id} 账户={account_ids} push={push}')
    return commands

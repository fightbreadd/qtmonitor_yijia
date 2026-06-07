import json
import logging
import os
import socket
from datetime import datetime
from typing import Optional
from utils.resource_path import app_dir

_r_ctrl = None

# ── 日志配置 ────────────────────────────────────────────────────
_LOG_DIR  = os.path.join(app_dir(), 'logs')
_LOG_PATH = os.path.join(_LOG_DIR, 'ctrl.log')
os.makedirs(_LOG_DIR, exist_ok=True)

_logger = logging.getLogger('qtmonitor.ctrl')
if not _logger.handlers:
    _handler = logging.FileHandler(_LOG_PATH, encoding='utf-8')
    _handler.setFormatter(logging.Formatter('%(message)s'))
    _logger.addHandler(_handler)
    _logger.setLevel(logging.INFO)

# 取本机出口 IP（连接外部时使用的接口地址）
def _local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('47.107.144.129', 6370))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return socket.gethostbyname(socket.gethostname())

_LOCAL_IP = _local_ip()


def _get():  # 懒初始化：首次 send 时建连，避免启动时无谓的网络握手
    global _r_ctrl
    if _r_ctrl is None:
        from .db_client import make_redis_ctrl
        _r_ctrl = make_redis_ctrl()
    return _r_ctrl


# Operation status: op:status:{op_type}:{code}
OP_BUY = 1
OP_SELL = 2
OP_CANCEL = 3


def _status_key(code: str, op_type=None) -> str:
    op = op_type or OP_CANCEL
    return f'op:status:{op}:{code}'


def _status_account(extra: dict, acc_id=None) -> str:
    for name_key in ('account', 'account_name', 'usr', 'acc_name'):
        val = extra.get(name_key)
        if val not in (None, ''):
            return str(val)
    val = extra.get('acc_id', acc_id)
    if val not in (None, ''):
        return str(val)
    return '_all'


def _loads_status_map(raw) -> dict:
    if not raw:
        return {}
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8')
    payload = json.loads(raw)
    if isinstance(payload, dict) and 'status' not in payload:
        return payload
    return {}


def set_status(code: str, status, **extra) -> bool:
    """Write operation status to Redis db=2.

    New layout: op:status:{1 buy | 2 sell | 3 cancel}:{code} -> {account: status}
    """
    global _r_ctrl
    op_type = extra.get('op_type') or extra.get('strategy') or OP_CANCEL
    account = _status_account(extra)
    key = _status_key(code, op_type)
    try:
        r = _get()
        for _ in range(3):
            pipe = r.pipeline()
            try:
                pipe.watch(key)
                data = _loads_status_map(pipe.get(key))
                data[account] = status
                pipe.multi()
                pipe.set(key, json.dumps(data, ensure_ascii=False))
                pipe.execute()
                print(f'[ctrl.status] SET {key}[{account}] => {status}')
                return True
            except Exception as e:
                if e.__class__.__name__ == 'WatchError':
                    continue
                raise
            finally:
                try:
                    pipe.reset()
                except Exception:
                    pass
        print(f'[warn] ctrl.set_status retry exceeded: {key}')
        return False
    except Exception as e:
        print(f'[warn] ctrl.set_status failed: {e}')
        _r_ctrl = None
        return False


def get_status(code: str, acc_id=None, op_type=None, account=None) -> Optional[dict]:
    """Read operation status from Redis db=2; returns a legacy-like status field."""
    global _r_ctrl
    op = op_type or OP_CANCEL
    key = _status_key(code, op)
    try:
        raw = _get().get(key)
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode('utf-8')
        payload = json.loads(raw)
        if isinstance(payload, dict) and 'status' in payload:
            return payload
        if not isinstance(payload, dict):
            return None
        label = account if account not in (None, '') else _status_account({}, acc_id)
        value = payload.get(label)
        if value is None and payload:
            value = next(iter(payload.values()))
        return {'code': code, 'op_type': op, 'status': value, 'accounts': payload}
    except Exception as e:
        print(f'[warn] ctrl.get_status failed: {e}')
        _r_ctrl = None
        return None


def clear_status(code: str, acc_id=None, op_type=None, account=None) -> bool:
    """Delete an operation status key, or only one account field when provided."""
    global _r_ctrl
    op = op_type or OP_CANCEL
    key = _status_key(code, op)
    try:
        if account in (None, '') and acc_id in (None, ''):
            _get().delete(key)
            print(f'[ctrl.status] DEL {key}')
            return True
        raw = _get().get(key)
        data = _loads_status_map(raw)
        label = account if account not in (None, '') else _status_account({}, acc_id)
        data.pop(label, None)
        if data:
            _get().set(key, json.dumps(data, ensure_ascii=False))
        else:
            _get().delete(key)
        print(f'[ctrl.status] DEL {key}[{label}]')
        return True
    except Exception as e:
        print(f'[warn] ctrl.clear_status failed: {e}')
        _r_ctrl = None
        return False


def send(payload: dict, key: str = 'ctrl:trade:switch'):  # 发指令到 Redis 队列并写审计日志；失败自动重连
    global _r_ctrl
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    try:
        _get().lpush(key, json.dumps(payload, ensure_ascii=False))
        _get().expire(key, 43200)  # 12h TTL
        line = f'{ts} | ip={_LOCAL_IP} | {json.dumps(payload, ensure_ascii=False)}'
        _logger.info(line)
        print(f'[ctrl] {line}')
    except Exception as e:
        err_line = f'{ts} | ip={_LOCAL_IP} | ERROR={e} | {json.dumps(payload, ensure_ascii=False)}'
        _logger.error(err_line)
        print(f'[warn] ctrl.send failed: {e}')
        _r_ctrl = None  # 置 None 使下次调用 _get() 自动重新建连

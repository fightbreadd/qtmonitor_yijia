import json
import logging
import os
import socket
from datetime import datetime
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

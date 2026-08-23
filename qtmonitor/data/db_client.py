import os
import redis
from pymongo import MongoClient
from utils.resource_path import resource_path, app_dir

_SSL  = resource_path('ssl')


def _load_env() -> None:
    """从应用目录下的 .env 加载环境变量（不覆盖已存在的变量）。"""
    env_path = os.path.join(app_dir(), '.env')
    if not os.path.isfile(env_path):
        return
    with open(env_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_env()

def _make_redis(db: int) -> redis.Redis:
    """构造 Redis 连接（行情/控制队列共用同一套 SSL 与超时配置）。"""
    return redis.Redis(
        host='47.107.144.129', port=6370, db=db,
        ssl=True,
        ssl_ca_certs=os.path.join(_SSL, 'ca.crt'),
        ssl_certfile=os.path.join(_SSL, 'redis.crt'),
        ssl_keyfile=os.path.join(_SSL, 'redis.key'),
        ssl_check_hostname=False,
        
        decode_responses=True,
        socket_timeout=5,
        socket_connect_timeout=5,
        socket_keepalive=True,
    )


def make_redis() -> redis.Redis:  # db=1：行情数据（tick snapshot / stream）
    return _make_redis(db=1)


def make_redis_ctrl() -> redis.Redis:  # db=2：指令队列，lpush 写入，C++ 后端 brpop 消费
    return _make_redis(db=2)


def make_redis_quote(decode_responses: bool = True) -> redis.Redis:  # 新行情库 10.0.0.5:6370 db=1：tick / stock_static / code_type / List50 / QxList（无 SSL、无密码）
    return redis.Redis(
        host='10.0.0.5', port=6370, db=1,
        decode_responses=decode_responses,
        socket_timeout=5,
        socket_connect_timeout=5,
        socket_keepalive=True,
    )


def make_mongo() -> MongoClient:  # writer 账号，可读可写
    return MongoClient(
        host='47.107.144.129', port=27017,
        username='writer', password=os.environ['MONGO_PASSWORD'],
        authSource='admin',
        serverSelectionTimeoutMS=5000,
    )

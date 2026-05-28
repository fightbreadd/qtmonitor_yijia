import os
import redis
from pymongo import MongoClient

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SSL  = os.path.join(_BASE, 'ssl')

def make_redis() -> redis.Redis:  # db=1：行情数据（tick snapshot / stream）
    return redis.Redis(
        host='47.107.144.129', port=6370, db=1,
        ssl=True,
        ssl_ca_certs=os.path.join(_SSL, 'ca.crt'),
        ssl_certfile=os.path.join(_SSL, 'redis.crt'),
        ssl_keyfile=os.path.join(_SSL, 'redis.key'),
        ssl_check_hostname=False,
        decode_responses=True,
        socket_timeout=5,
        socket_connect_timeout=5,
    )

def make_mongo() -> MongoClient:  # writer 账号，可读可写
    return MongoClient(
        host='47.107.144.129', port=27017,
        username=os.environ.get('MONGO_USER', 'writer'),
        password=os.environ.get('MONGO_PASS', ''),
        authSource='admin',
        serverSelectionTimeoutMS=5000,
    )


def make_redis_ctrl() -> redis.Redis:  # db=2：指令队列，lpush 写入，C++ 后端 brpop 消费
    return redis.Redis(
        host='47.107.144.129', port=6370, db=2,
        ssl=True,
        ssl_ca_certs=os.path.join(_SSL, 'ca.crt'),
        ssl_certfile=os.path.join(_SSL, 'redis.crt'),
        ssl_keyfile=os.path.join(_SSL, 'redis.key'),
        ssl_check_hostname=False,
        decode_responses=True,
        socket_timeout=5,
        socket_connect_timeout=5,
    )

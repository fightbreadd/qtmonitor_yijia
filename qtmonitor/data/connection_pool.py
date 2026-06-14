import threading
from data.db_client import make_redis, make_mongo

_redis_inst = None
_mongo_inst = None
_lock = threading.Lock()


def get_redis():
    """获取全局单例 Redis 连接（db=1），自动健康检查与重建。"""
    global _redis_inst
    # 快速路径：已有连接且健康
    if _redis_inst is not None:
        try:
            _redis_inst.ping()
            return _redis_inst
        except Exception:
            pass
    # 慢速路径：加锁重建
    with _lock:
        if _redis_inst is not None:
            try:
                _redis_inst.ping()
                return _redis_inst
            except Exception:
                _redis_inst = None
        _redis_inst = make_redis()
        return _redis_inst


def get_mongo():
    """获取全局单例 MongoClient，自动健康检查与重建。"""
    global _mongo_inst
    if _mongo_inst is not None:
        try:
            _mongo_inst.admin.command('ping')
            return _mongo_inst
        except Exception:
            pass
    with _lock:
        if _mongo_inst is not None:
            try:
                _mongo_inst.admin.command('ping')
                return _mongo_inst
            except Exception:
                _mongo_inst = None
        _mongo_inst = make_mongo()
        return _mongo_inst

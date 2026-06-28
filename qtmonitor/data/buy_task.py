"""买入任务数据层（桩）。

后续需要实现：
- 读取 MongoDB 账户列表并过滤当前用户可见账户。
- 读取/写入 Redis `SH{acc_id}StopBuy` / `SZ{acc_id}StopBuy`。
- 构造并推送 `strategy=1, type=10/11` 的买入管理指令。
"""

from datetime import datetime
from typing import List, Dict, Optional
from data.db_client import make_redis_ctrl
from data.ctrl import send as _send_ctrl


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]


def _stop_buy_key(acc_id: int, market: int) -> str:
    prefix = "SH" if market == 1 else "SZ"
    return f"{prefix}{acc_id}StopBuy"


def get_auto_buy_status(account_ids: List[int]) -> Dict[str, dict]:
    """读取账户级自动买入开关状态。

    Args:
        account_ids: 当前用户可见的账户 ID 列表。

    Returns:
        dict: key 为 `{acc_id}_{market}`，value 包含 acc_id/market/value。
              value 含义：1/3=开启，2=关闭，None=默认开启。
    """
    result = {}
    if not account_ids:
        return result
    try:
        r = make_redis_ctrl()
        pipe = r.pipeline()
        keys = []
        for acc_id in account_ids:
            for market in (1, 2):
                key = _stop_buy_key(acc_id, market)
                keys.append((acc_id, market, key))
                pipe.get(key)
        values = pipe.execute()
        for (acc_id, market, key), value in zip(keys, values):
            result[f"{acc_id}_{market}"] = {
                "acc_id": acc_id,
                "market": market,
                "key": key,
                "value": int(value) if value is not None else None,
            }
    except Exception as e:
        print(f"[warn] get_auto_buy_status failed: {e}")
    return result


def toggle_auto_buy(acc_id: int, market: int, open_val: int) -> bool:
    """切换账户级自动买入开关并推送指令。

    Args:
        acc_id: 账户 ID。
        market: 1=沪市，2=深市。
        open_val: 0=关闭，1=开启。

    Returns:
        bool: 是否成功。
    """
    try:
        new_value = 3 if open_val == 1 else 2
        key = _stop_buy_key(acc_id, market)
        r = make_redis_ctrl()
        r.set(key, str(new_value))

        _send_ctrl({
            "account_id": acc_id,
            "strategy": 1,
            "type": 10,
            "auto": 1,
            "open": open_val,
            "market": market,
            "send_time": _now(),
        })
        return True
    except Exception as e:
        print(f"[warn] toggle_auto_buy failed: {e}")
        return False


def get_account_ids_for_user(user_syslist: Optional[List[int]] = None) -> List[int]:
    """获取当前用户可见账户 ID 列表（桩）。

    TODO: 从 MongoDB `UST_Cloud.accountinfo` 或 `Front_Info.CustomList` 读取，
          并用 user_syslist 过滤。
    """
    # 临时返回空列表，由调用方提供；后续实现真实查询。
    return user_syslist or []

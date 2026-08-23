"""买入任务数据层。

- 读取 MongoDB 账户列表并过滤当前用户可见账户（由调用方传入）。
- 读取/写入 Redis 自动买入开关，兼容两种 key 格式（对齐 Web 终端）：
    旧格式 SH{acc_id}StopBuy / SZ{acc_id}StopBuy（读取优先）
    新格式 StopBuy:{market}:{acc_id}
  写入时两种格式同时更新；两个 Redis 实例（47 db=2 控制库、10.0.0.5 db=1 行情库）都写。
  value 语义：1/3=开启，2=关闭，key 不存在=默认开启。
- 构造并推送 `strategy=1, type=10` 的自动买入管理指令（批量时聚合 account_ids 单条推送）。
"""

from datetime import datetime
from typing import List, Dict, Optional
from data.db_client import make_redis_ctrl, make_redis_quote
from data.ctrl import send as _send_ctrl


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]


def _stop_buy_key(acc_id: int, market: int) -> str:
    prefix = "SH" if market == 1 else "SZ"
    return f"{prefix}{acc_id}StopBuy"


def _stop_buy_key_new(acc_id: int, market: int) -> str:
    return f"StopBuy:{market}:{acc_id}"


def get_auto_buy_status(account_ids: List[int]) -> Dict[str, dict]:
    """读取账户级自动买入开关状态。

    同时查询 ctrl 库（47 db=2）和 quote 库（10.0.0.5 db=1）的两种 key 格式，
    优先级：旧格式@ctrl → 新格式@ctrl → 旧格式@quote → 新格式@quote。

    Args:
        account_ids: 当前用户可见的账户 ID 列表。

    Returns:
        dict: key 为 `{acc_id}_{market}`，value 包含 acc_id/market/value。
              value 含义：1/3=开启，2=关闭，None=默认开启。
    """
    result = {}
    if not account_ids:
        return result
    pairs = [(acc_id, market) for acc_id in account_ids for market in (1, 2)]
    try:
        rc = make_redis_ctrl()
        pipe = rc.pipeline()
        for acc_id, market in pairs:
            pipe.get(_stop_buy_key(acc_id, market))
            pipe.get(_stop_buy_key_new(acc_id, market))
        ctrl_vals = pipe.execute()
    except Exception as e:
        print(f"[warn] get_auto_buy_status ctrl failed: {e}")
        ctrl_vals = [None] * (len(pairs) * 2)
    try:
        rq = make_redis_quote()
        pipe = rq.pipeline()
        for acc_id, market in pairs:
            pipe.get(_stop_buy_key(acc_id, market))
            pipe.get(_stop_buy_key_new(acc_id, market))
        quote_vals = pipe.execute()
    except Exception as e:
        print(f"[warn] get_auto_buy_status quote failed: {e}")
        quote_vals = [None] * (len(pairs) * 2)

    for i, (acc_id, market) in enumerate(pairs):
        value = None
        for v in (ctrl_vals[i * 2], ctrl_vals[i * 2 + 1],
                  quote_vals[i * 2], quote_vals[i * 2 + 1]):
            if v is not None:
                try:
                    value = int(v)
                except (TypeError, ValueError):
                    value = None
                break
        result[f"{acc_id}_{market}"] = {
            "acc_id": acc_id,
            "market": market,
            "key": _stop_buy_key(acc_id, market),
            "value": value,
        }
    return result


def _write_keys(acc_id: int, market: int, new_value: int) -> None:
    """同时写两种格式 key 到 ctrl 库与 quote 库（共 4 个 SET），单点失败仅告警。"""
    keys = (_stop_buy_key(acc_id, market), _stop_buy_key_new(acc_id, market))
    for make, label in ((make_redis_ctrl, 'ctrl'), (make_redis_quote, 'quote')):
        try:
            r = make()
            for key in keys:
                r.set(key, str(new_value))
        except Exception as e:
            print(f"[warn] write StopBuy keys({label}) failed: {e}")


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
        _write_keys(acc_id, market, new_value)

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


def batch_toggle_auto_buy(account_ids: List[int], market: int, open_val: int) -> bool:
    """一键批量切换某市场全部账户的自动买入开关（对齐 Web 终端）。

    每个账户写两种格式 key（开启=3 / 关闭=2），
    指令只推一条聚合指令（携带 account_ids 列表）。

    Args:
        account_ids: 账户 ID 列表。
        market: 1=沪市，2=深市。
        open_val: 0=关闭，1=开启。
    """
    if not account_ids:
        return False
    try:
        new_value = 3 if open_val == 1 else 2
        for acc_id in account_ids:
            _write_keys(acc_id, market, new_value)

        _send_ctrl({
            "account_id": account_ids[0],
            "account_ids": list(account_ids),
            "strategy": 1,
            "type": 10,
            "auto": 1,
            "open": open_val,
            "market": market,
            "send_time": _now(),
        })
        return True
    except Exception as e:
        print(f"[warn] batch_toggle_auto_buy failed: {e}")
        return False


def get_account_ids_for_user(user_syslist: Optional[List[int]] = None) -> List[int]:
    """获取当前用户可见账户 ID 列表（由调用方过滤后传入）。"""
    return user_syslist or []

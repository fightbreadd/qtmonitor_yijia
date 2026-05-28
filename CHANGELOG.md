# qtmonitor 修复记录

---

## 2026-05-28

### 代码审查发现的问题（/areview）

通过五轴代码审查发现以下问题，本次修复其中 3 项：

| 等级 | 问题 | 状态 |
|------|------|------|
| Critical | `db_client.py` MongoDB 密码明文硬编码 | 待处理 |
| Important | `db_client.py` TLS `ssl_check_hostname=False` | 待处理 |
| Important | `ctrl.send()` 失败静默吞掉，调用方无感知 | 待处理 |
| Important | 线程无停止机制 | ✅ 已修复 |
| Important | `_ALLOWED_IDS` 重复定义 | ✅ 已修复 |
| Important | `_CancelWorker` 每 2s 全量查静态表 | 待处理 |
| Important | 订单聚合逻辑在两处重复 | 待处理 |

---

### Fix 1：线程无停止机制

**文件：** `ui/left_panel.py`、`ui/right_panel.py`、`ui/main_window.py`

**问题：** 三个后台线程（`_CancelWorker`、`_StreamWorker`、右侧刷新 `_Worker`）均为裸 `while True`，
关闭窗口时进程无法正常退出。

**修复：**
- `while True` → `while not self.isInterruptionRequested()`
- `main_window.py` 新增 `closeEvent`，关窗时调用 `requestInterruption()` + `wait(3000)`

```python
# main_window.py 新增
def closeEvent(self, event):
    for attr in ('_stream_worker', '_cancel_worker'):
        w = getattr(self._left, attr, None)
        if w and w.isRunning():
            w.requestInterruption()
            w.wait(3000)
    w = getattr(self._right, '_worker', None)
    if w and w.isRunning():
        w.requestInterruption()
        w.wait(3000)
    event.accept()
```

---

### Fix 2：`_ALLOWED_IDS` 重复定义

**文件：** `data/live_data.py`

**问题：** `load_all` 和 `refresh_orders` 各自定义了一份完全相同的局部变量，
添加新账号时必须改两处，漏改一处会导致刷新前后资产列表不一致。

**修复：** 提取为模块级常量，两个函数共用：

```python
# 顶部新增
_ALLOWED_ASSET_IDS = {3, 22, 23, 24, 30, 96}

# 两处局部定义删除，引用改为常量
if aid not in _ALLOWED_ASSET_IDS or market not in (1, 2):
```

---

### Fix 3：sell_panel 写入 Redis 的字段名语义化

**文件：** `widgets/sell_panel.py`

**问题：** 所有策略发送到 Redis 的 payload 统一用 `param1`/`param2` 作为字段名，
后端 C++ 无法通过字段名区分参数含义。

**修复：** 按策略类型映射到语义字段名：

| 策略 | param1 → | param2 → |
|------|----------|----------|
| 定时定量 | `each_vol`（股）| `interval_ms`（毫秒）|
| 定时定比例卖出 | `ratio`（%）| `interval_ms`（毫秒）|
| 封单下降比例 | `ratio`（%）| `interval_ms`（毫秒）|
| 低买一量 | `b1vol`（手）| 无 |
| 委卖跟单 | `sellvol`（手）| 无 |

新增辅助方法 `_param_keys(stype)` 和 `_build_params(stype)`，
4 处 `_send_ctrl` 调用改为 `**self._build_params(st.get("type",""))`。

**修复后 payload 示例（定时定量）：**
```json
{
  "code": "000950",
  "strategy": 2,
  "sell_type": 2,
  "open": 1,
  "stype": "定时定量",
  "each_vol": 2000,
  "interval_ms": 3000
}
```

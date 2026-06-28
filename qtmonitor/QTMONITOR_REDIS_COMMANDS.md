# qtmonitor 桌面端 Redis 交互与指令说明文档

> 适用范围：`qtmonitor/` 目录下的 PyQt6 桌面监控端代码。  
> 更新日期：2026-06-22

---

## 1. 概述

qtmonitor 通过 Redis 完成三类核心工作：

1. **实时数据读取**：行情 `tick$:{market}$:{code}`、逐笔 Stream `SZticksnap` / `SHticksnap` / `SZtickstream`。
2. **操作状态持久化**：`op:status:{op_type}:{code}` 保存各账户的按钮开关状态（撤单/卖出）。
3. **交易指令下发**：所有撤单、卖出、按钮切换指令最终通过 `lpush('ctrl:trade:switch', JSON)` 写入指令队列，由 C++ 后端消费。

---

## 2. Redis 连接配置

配置硬编码于：`data/db_client.py`

| 客户端 | 地址 | 库 | 主要用途 |
|---|---|---|---|
| `make_redis()` | `47.107.144.129:6370` | `db=1` | 行情数据、tick 快照、Stream 读取 |
| `make_redis_ctrl()` | `47.107.144.129:6370` | `db=2` | 操作状态、指令队列 `ctrl:trade:switch` |
| `make_mongo()` | `47.107.144.129:27017` | `authSource=admin` | 业务数据：持仓、委托、账户、资产 |

**MongoDB 认证：**
- 用户名：`writer`
- 密码：`Zara52%+8`（硬编码）

**Redis SSL 证书：**
- `ssl/ca.crt` — CA 根证书
- `ssl/redis.crt` — 客户端证书
- `ssl/redis.key` — 客户端私钥

---

## 3. Redis 数据结构与 Key 说明

### 3.1 操作状态

| Key | 类型 | 示例 | Value 说明 |
|---|---|---|---|
| `op:status:{op_type}:{code}` | String | `op:status:2:603993` | JSON：`{"account": "账号3", "status": 1}` 或 `{account: status}` 映射表 |

`op_type` 取值：

- `1`：买入操作（`Auto_Buy`，用于个股级自动买入开关/白名单；账户级自动买入开关见 [3.6 自动买入状态](#36-自动买入状态)）
- `2`：卖出操作（`Auto_Sell`）
- `3`：撤单操作（`Cancel_Order`）

**状态值：**
- `0` / `False` / `"0"` / `"off"` / `"closed"` — 关闭
- `1` / `True` / `"1"` — 开启

### 3.2 指令队列

| Key | 类型 | 说明 |
|---|---|---|
| `ctrl:trade:switch` | List | 所有交易指令统一 `lpush` 到该列表，C++ 后端 `brpop` 消费 |

### 3.3 实时行情

| Key | 类型 | 示例 | Value 说明 |
|---|---|---|---|
| `tick$:{market}$:{code}` | String | `tick$:2$:000001` | JSON：`{"last_pr": 12.34, "total_trade_vol": 123456, ...}` |

`market`：`1=沪市`，`2=深市`。

### 3.4 逐笔 Stream

| Stream 名 | 说明 |
|---|---|
| `SZticksnap` | 深市 50 档快照，字段 `message` 含 `code`、`vol_list`（50 档量能列表） |
| `SHticksnap` | 沪市 50 档快照，字段同上 |
| `SZtickstream` | 深市全息逐笔，字段 `message` 含 `code`、`vol_list`（逐笔列表） |

### 3.5 操作状态 Legacy Key（兼容旧版）

| Key 模式 | 说明 |
|---|---|
| `op:status:Auto_Sell:{code}` | 旧版卖出状态，兼容读取 |
| `op:status:2:{code}` | 新版卖出状态 |
| `op:status:Cancel_Order:{code}` | 撤单状态 |

### 3.6 自动买入状态

账户级自动买入开关按**账号 + 市场**维度存储，与 `op:status:{op_type}:{code}` 的个股级状态分离。

| Key | 类型 | 示例 | 说明 |
|---|---|---|---|
| `SH{acc_id}StopBuy` | String | `SH3StopBuy` | 沪市账户 `acc_id` 的自动买入总开关 |
| `SZ{acc_id}StopBuy` | String | `SZ3StopBuy` | 深市账户 `acc_id` 的自动买入总开关 |

**状态值：**

| value | 含义 | 按钮显示 |
|---|---|---|
| key 不存在 | 默认开启 | "关闭自动买入" |
| `1` / `3` | 开启 | "关闭自动买入" |
| `2` | 关闭 | "开启自动买入" |
| 其他 | 异常 | "未知" |

**市场前缀：** `SH=沪市`，`SZ=深市`。

**Redis 库**：与操作状态、指令队列同属 `db=2`（`make_redis_ctrl()`），与 qtmonitor 现有控制通道一致。

---

## 4. 界面按钮逻辑与 Redis 传输指令

### 4.1 撤单界面 — 股票卡片动态显示

- **触发条件**：MongoDB `UST_Cloud.userorder` 中存在 `side=1`（买入）且 `cancelable=True` 的委托
- **前端组件**：`LeftPanel` + `StockCard`（动态创建/销毁）
- **数据刷新**：`CancelWorker` 每 **2 秒** 查询 MongoDB，更新卡片用户数据
- **Stream 驱动**：`StreamWorker` 每 **100 毫秒** 读取 Redis Stream，更新五十档量能矩阵
- **卡片过期**：无用户数据超过 `_STREAM_TTL`（10 秒）自动隐藏，有新委托时重新显示

**自动重置逻辑**（`LeftPanel._apply_cancel_refresh`）：
- 当股票重新出现在撤单界面时，若 Redis 中 `op:status:Cancel_Order:{code}` 的 `status=1`，则自动重置为 `0`
- 同理，新 code 首次出现时也会触发该重置

---

### 4.2 持仓界面 — "启动/关闭卖出"

- **前端按钮**：`RightPanel` 中昨持仓表格每行的操作按钮
- **状态判断**：根据 `RightPanel._sell_toggle_states[(acc_id, code)]` 或 Redis `op:status:2:{code}`
  - 当前显示"关闭卖出" → 点击后变为"启动卖出"
  - 当前显示"启动卖出" → 点击后变为"关闭卖出"
- **点击行为**：`RightPanel._bind_sell_toggle()`
- **Redis 写操作**：
  1. `lpush('ctrl:trade:switch', JSON)` — 发送指令到 C++ 后端
  2. `set('op:status:2:{code}', JSON)` — 更新操作状态（通过 `ctrl.set_status()`）

**推送指令 JSON**（卖出按钮切换）：

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 0,
    "strategy": 2,
    "type": 1,
    "auto": 1,
    "send_time": "2026-06-15 09:30:00.123"
}
```

| 字段 | 说明 |
|---|---|
| `code` | 股票代码，6 位字符串 |
| `account_id` | 账户 ID |
| `open` | `0=关闭` / `1=开启` |
| `strategy` | `2=卖出策略` |
| `type` | `1=定时定量`（按钮切换时默认策略类型） |
| `auto` | `1=按钮状态切换` |
| `send_time` | 发送时间戳 |

---

### 4.3 委托列表 — "撤单"（按单号撤单）

- **前端按钮**：买委托列表 / 卖委托列表每行的"撤单"按钮
- **前端组件**：`RightPanel._build_order_table()` 中的 `btnTableCancel`
- **点击行为**：`RightPanel._bind_order_cancel()`
  1. 若 `settings.json` 中 `confirm_cancel=true`，弹确认框展示：账号、股票、价格、数量、报单编号
  2. 确认后发送撤单指令
- **Redis 写操作**：`lpush('ctrl:trade:switch', JSON)`（通过 `ctrl.send()`）

**推送指令 JSON**（按单号撤单）：

```json
{
    "account_id": 3,
    "send_time": "2026-06-15 09:30:00.123",
    "strategy": 3,
    "type": 1,
    "order_id": 100027,
    "auto": 0,
    "open": 1,
    "code": "603993"
}
```

| 字段 | 说明 |
|---|---|
| `account_id` | 账户 ID |
| `send_time` | 发送时间戳 |
| `strategy` | `3=撤单策略` |
| `type` | `1=撤单一` |
| `order_id` | MongoDB `userorder.order_id` |
| `auto` | `0=直接执行/手动指令` |
| `open` | 固定 `1`（执行） |
| `code` | 股票代码，6 位字符串 |

---

### 4.4 委托列表 — "撤单"（按股票撤全部）

**推送指令 JSON**（按股票撤全部，每个账户一条）：

```json
{
    "account_id": 3,
    "send_time": "2026-06-15 09:30:00.123",
    "strategy": 3,
    "type": 2,
    "auto": 0,
    "open": 1,
    "code": "603993"
}
```

| 字段 | 说明 |
|---|---|
| `account_id` | 账户 ID |
| `send_time` | 发送时间戳 |
| `strategy` | `3=撤单策略` |
| `type` | `2=撤全部` |
| `auto` | `0=直接执行/手动指令` |
| `open` | 固定 `1`（执行） |
| `code` | 股票代码，6 位字符串 |

---

### 4.5 卖出界面 — 卖出策略配置

- **前端组件**：`SellPanel`（`widgets/sell_panel.py`）
- **策略配置来源**：`settings.json`
- **策略类型**：
  - `定时定量` — 固定间隔、固定数量卖出
  - `定时定比例卖出` — 固定间隔、按持仓比例卖出
  - `低买一量` — 低价买入策略（预留）
- **配置参数**：
  - `param1`：数量/比例/时间间隔
  - `param2`：价格/时间间隔
- **策略执行推送指令 JSON**（定时定量）：

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 1,
    "auto": 0,
    "follow": 1,
    "price": 1911,
    "vol": 5000,
    "interval_ms": 500,
    "each_vol": 1000,
    "send_time": "2026-06-15 09:30:00.123"
}
```

- **策略执行推送指令 JSON**（定时定比例）：

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 2,
    "auto": 0,
    "follow": 1,
    "price": 1911,
    "vol": 5000,
    "interval_ms": 500,
    "ratio": 50,
    "send_time": "2026-06-15 09:30:00.123"
}
```

- **策略执行推送指令 JSON**（低买一量 / 委卖跟单 / 封单下降比例）：

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 3,
    "auto": 0,
    "send_time": "2026-06-15 09:30:00.123"
}
```

| 字段 | 说明 |
|---|---|
| `code` | 股票代码，6 位字符串 |
| `account_id` | 账户 ID |
| `open` | `1=开启/执行` |
| `strategy` | `2=卖出策略` |
| `type` | 卖出策略类型：`1=定时定量`, `2=定时定比例`, `3=低买一量`, `4=委卖跟单`, `5=封单下降比例` |
| `auto` | `0=直接执行/手动指令` |
| `follow` | 跟盘档位（买 1~买 10） |
| `price` | 卖出限价，统一转换为分，例如 `19.11` 元 → `1911` |
| `vol` | 卖出股数 |
| `interval_ms` | 定时卖间隔毫秒 |
| `each_vol` | 定时定量每笔数量 |
| `ratio` | 定时定比例持仓比例（`1~100`） |
| `send_time` | 发送时间戳 |

- **设置弹窗**：`SettingsDialog`（`widgets/settings_dialog.py`）

### 4.6 买入界面 — "开启/关闭自动买入"

- **前端组件**：`BuyPanel`（`widgets/buy_panel.py`），作为独立标签页嵌入 `LeftPanel`，与"撤单界面"通过顶部标签切换
- **数据来源**：`data/buy_task.py` 读取 MongoDB `UST_Cloud.accountinfo` 获取当前用户可见账户，并读取 Redis `SH/SZ{acc_id}StopBuy` 初始化开关状态
- **界面布局**：账户列表表格，每行显示账号名称、市场（沪/深）、当前自动买入状态；每行操作列放置切换按钮
- **状态判断**：根据 Redis `SH{acc_id}StopBuy` / `SZ{acc_id}StopBuy`
  - key 不存在或 value 为 `1`/`3`：按钮显示"关闭自动买入"
  - value 为 `2`：按钮显示"开启自动买入"
- **点击行为**：`BuyPanel._bind_auto_buy_toggle(btn, acc_id, market)`
  - 当前显示"关闭自动买入" → 点击后设置 value=`2`，按钮变为"开启自动买入"，推送 `open=0`
  - 当前显示"开启自动买入" → 点击后设置 value=`3`，按钮变为"关闭自动买入"，推送 `open=1`
- **Redis 写操作**：
  1. `set('SH{acc_id}StopBuy', value)` / `set('SZ{acc_id}StopBuy', value)` —— 更新自动买入总开关（直接调用 `make_redis_ctrl()`）
  2. `lpush('ctrl:trade:switch', JSON)` —— 发送指令到 C++ 后端（通过 `ctrl.send()`）

**推送指令 JSON**（账户级自动买入管理）：

```json
{
    "account_id": 3,
    "send_time": "2026-06-15 09:30:00.123",
    "strategy": 1,
    "type": 10,
    "auto": 1,
    "open": 0,
    "market": 1
}
```

| 字段 | 说明 |
|---|---|
| `account_id` | 账户 ID |
| `send_time` | 发送时间戳 |
| `strategy` | `1=买入策略` |
| `type` | `10=管理自动买入` |
| `auto` | `1=按钮状态切换` |
| `open` | `0=关闭`, `1=开启` |
| `market` | `1=沪市`, `2=深市` |

> **预留扩展**：个股级买入白名单/黑名单计划使用 `op:status:1:{code}` 与 `type=11`（管理股票类型），当前版本仅实现账户级总开关。

---

## 5. 指令字段规范

| 字段 | 类型 | 取值 | 说明 |
|---|---|---|---|
| `strategy` | int | `1/2/3` | `1=买入`, `2=卖出`, `3=撤单` |
| `type` | int | `0/1/2/3/4/5/10/11` | 卖出：`0=手动卖`, `1=定时定量`, `2=定时定比例`, `3=低买一量`, `4=委卖跟单`, `5=封单下降比例`；撤单：`1=撤单一`, `2=撤全部`；买入任务管理：`10=管理自动买入`, `11=管理股票类型（预留）` |
| `auto` | int | `0/1` | `0=直接执行/手动指令`, `1=按钮状态切换` |
| `open` | int | `0/1` | `0=关闭/无效`, `1=开启/执行` |
| `account_id` | int | - | 账户 ID |
| `code` | str | - | 股票代码，6 位字符串，如 `"000001"`、`"603993"` |
| `order_id` | int | - | 撤单时指定的 MongoDB `userorder.order_id` |
| `vol` | int | - | 卖出股数 |
| `price` | int | - | 卖出价格/限价，统一转换为分，例如 `19.11` 元 → `1911` |
| `follow` | int | `1~10` | 自动卖跟盘档位（买 1~买 10） |
| `interval_ms` | int | >0 | 定时卖间隔毫秒 |
| `each_vol` | int | >0 | 定时定量每笔数量 |
| `ratio` | int | `1~100` | 定时定比例持仓比例 |
| `send_time` | str | - | 毫秒级时间字符串，如 `2026-06-15 09:30:00.123` |

**注意**：所有指令统一携带 `send_time` 字段，价格统一以"分"为单位的整数写入指令队列。

---

## 6. 界面数据来源

| 界面 | 数据源 | 说明 |
|---|---|---|
| 撤单界面（LeftPanel） | MongoDB `UST_Cloud.userorder` + Redis Stream | 只展示有 `cancelable=True` 买入委托的股票，实时更新 fifty 档量能 |
| 今持仓 | MongoDB `UST_Cloud.userposition` + Redis `tick$:*` | 当日买入或初始持仓为 0 的持仓，用 `last_pr` 计算市值与盈亏 |
| 昨持仓 | MongoDB `UST_Cloud.userposition` + Redis `tick$:*` | 初始持仓 > 0 的历史持仓，可启动/关闭卖出 |
| 买委托 | MongoDB `UST_Cloud.userorder` | `side=1`，按时间倒序 |
| 卖委托 | MongoDB `UST_Cloud.userorder` | `side=2`，按时间倒序 |
| 账号资产 | MongoDB `UST_Cloud.userasset` | 按市场（沪/深）汇总，只显示 `_ALLOWED_ASSET_IDS` 中的账户 |
| 用户摘要 | MongoDB `UST_Cloud.accountinfo` + `Front_Info.CustomList` | 顶部栏显示用户名、总资产、可用保证金 |
| 卖出目标 | MongoDB `UST_Cloud.user_sell_task` | 状态 `status=1` 的卖出任务股票 |
| 买入任务管理 | MongoDB `UST_Cloud.accountinfo` + Redis `SH/SZ{acc_id}StopBuy` | 按账户+市场维度展示并切换自动买入总开关 |

---

## 7. 数据刷新机制

| 刷新源 | 触发方式 | 间隔 | 说明 |
|---|---|---|---|
| 行情 Stream | `StreamWorker` (QThread) | 100ms | 从 Redis Stream `SZticksnap` / `SHticksnap` / `SZtickstream` 读取 |
| 可撤订单 | `CancelWorker` (QThread) | 2s | 查询 MongoDB `userorder`，更新 LeftPanel 卡片 |
| 持仓/委托/资产 | `RefreshWorker` (QThread) / WebSocket | 5s | 刷新 `trade_hold`, `past_hold`, `buy_ordin`, `sell_ordin`, `usr_asset` |
| 自动买入状态 | `BuyPanel` 定时器 / 手动刷新 | 5s | 读取 `SH/SZ{acc_id}StopBuy`，刷新按钮显示状态 |
| 每日重置 | `QTimer` 定时器 | 每日 08:00 | 清空 Redis db=2 状态、刷新缓存、重新加载静态表 |
| 手动刷新 | 标题栏"刷新"按钮 | 即时 | 触发 `LeftPanel.manual_refresh()` + `RightPanel.manual_refresh()` |

---

## 8. 注意事项

1. **指令出口唯一**：所有交易指令统一通过 `ctrl.send()` → `lpush('ctrl:trade:switch', JSON)` 写入，由 C++ 后端消费，不存在其他写入通道。
2. **状态持久化**：操作状态保存在 Redis `db=2` 的 `op:status:{op_type}:{code}`；账户级自动买入开关保存在 `SH/SZ{acc_id}StopBuy`。服务端重启后状态不丢失（24h TTL）。
3. **乐观锁机制**：`ctrl.set_status()` 使用 Redis Pipeline + Watch 实现乐观锁，重试 3 次，避免并发覆盖。
4. **双模式运行**：
   - **WebSocket 模式**：连接服务端 `ws://111.9.14.34:8765`，接收服务端推送，客户端轻量
   - **本地直连模式**：fallback 直接连接 Redis + MongoDB，适用于调试或单机运行
5. **日级缓存**：`live_data._STATIC` 缓存 `stocklist` / `accountinfo` / `CustomList`，当日首次调用后不再重复查询，每日重置时清空。
6. **Stream 缓存**：`live_data._STREAM_CACHE` 缓存最近 tick 数据，用于快速构建五十档矩阵，跨日重置时清空。
7. **测试代码过滤**：`000001`（平安银行）和 `600000`（浦发银行）作为测试代码，在所有查询和广播中自动过滤。
8. **账户白名单**：资产显示仅包含 `_ALLOWED_ASSET_IDS = {3, 22, 23, 24, 30, 96}` 中的账户，其他账户不展示。
9. **价格单位**：界面显示为元（如 `19.11`），指令传输保持元（浮点），由后端统一转换为分。
10. **代码格式**：所有内部使用的 `code` 均为 6 位字符串，如 `"000001"`、`"603993"`，无前缀。
11. **WebSocket 断线重连**：客户端 WebSocket 断开时自动等待 3 秒后重连，服务端通过 `dead` 集合自动清理失效连接。
12. **资源路径兼容**：`utils.resource_path()` 同时兼容开发环境（项目根目录）和 PyInstaller 打包后（`sys._MEIPASS` 临时目录）。
13. **日志审计**：所有指令通过 `ctrl.send()` 时写入 `logs/ctrl.log`，格式：`YYYY-MM-DD HH:MM:SS.ms | ip={local_ip} | {json_payload}`。
14. **字体回退**：优先使用文泉驿（Linux），回退到微软雅黑（Windows），确保中文显示正常。
15. **SSL 连接**：Redis 使用 SSL 证书认证，证书文件打包在 `ssl/` 目录，通过 `resource_path()` 解析。
16. **自动买入开关约定**：`SH/SZ{acc_id}StopBuy` 中，`1`/`3` 表示开启，`2` 表示关闭，key 不存在时默认开启。每日重置时建议清空这些 key，与 `op:status:*` 一并清理。
17. **买入指令 `open` 字段**：账户级自动买入管理（`strategy=1, type=10`）必须携带 `open` 和 `market` 字段；按钮开启时 `open=1` 并设置 value=`3`，关闭时 `open=0` 并设置 value=`2`。
18. **代码格式一致性**：所有写入 `ctrl:trade:switch` 的 `code` 均通过 `str(code).zfill(6)` 统一补零为 6 位字符串，确保下游处理格式一致。

---

## 9. 相关文件索引

| 文件 | 说明 |
|---|---|
| `main.py` | 客户端入口，初始化 PyQt6 + 数据加载 + WebSocket 连接 |
| `server.py` | 服务端入口，WebSocket 服务 + DataHub 数据中枢 |
| `ui/main_window.py` | 主窗口：无边框、标题栏、左右分栏、每日重置调度 |
| `ui/left_panel.py` | 左侧面板：撤单/买入标签切换、StockCard 动态管理、BuyPanel、Stream/Cancel Worker |
| `ui/right_panel.py` | 右侧面板：持仓/资产/委托表格、卖出面板、刷新 Worker |
| `widgets/stock_card.py` | 股票信息卡片：五十档量能矩阵、用户标签、涨跌停价 |
| `widgets/sell_panel.py` | 卖出策略面板：策略选择、参数配置、卖出执行 |
| `widgets/buy_panel.py` | 买入任务面板：账户+市场自动买入开关展示与切换 |
| `widgets/settings_dialog.py` | 设置弹窗：策略配置、确认开关 |
| `data/websocket_client.py` | WebSocket 客户端封装：连接、断线重连、回调注册 |
| `data/live_data.py` | 数据加载/刷新：load_all、refresh_orders、缓存管理 |
| `data/ctrl.py` | 指令控制：send、set_status、get_status、clear_status、日志审计 |
| `data/buy_task.py` | 买入任务数据：账户列表、自动买入开关读取/切换 |
| `data/db_client.py` | 数据库客户端工厂：Redis(db=1/2) + MongoDB 连接配置 |
| `data/connection_pool.py` | 连接池管理：Redis/MongoDB 连接复用 |
| `data/mock_data.py` | 模拟数据：所有数据源失败时的 fallback |
| `server/data_hub.py` | 数据中枢：客户端管理、三个后台线程、广播推送 |
| `utils/resource_path.py` | 资源路径解析：兼容开发环境和 PyInstaller 打包 |
| `settings.json` | 用户配置：交易策略、确认弹窗开关 |
| `styles/dark_theme.qss` | 暗色主题样式表 |

---

*文档结束*

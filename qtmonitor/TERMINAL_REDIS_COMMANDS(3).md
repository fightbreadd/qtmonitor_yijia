# 交易终端 Redis 交互与指令说明文档

> 适用范围：`terminal/` 目录下的交易终端二期代码及相关模板。
> 更新日期：2026-08-18

---

## 1. 概述

交易终端通过 Redis 完成三类核心工作：

1. **实时数据读取**：行情 `tick:*`、逐笔快照 `List50:{market}:{code}` / `QxList:{market}:{code}`（protobuf+zlib 压缩的 String key）、执行中任务 `ord$:*` / `tsk$:*`。
2. **按钮状态持久化**：`command_status:{type}:{code}` 保存各账户的按钮开关状态。
3. **交易指令下发**：所有撤单、卖出、按钮切换指令最终通过 `Rclient_47.rpush('usercommand', JSON)` 写入指令队列。

---

## 2. Redis 连接配置

配置文件：`config.ini`

```ini
[redis-47]
server=10.0.0.5
port=6370
db_num=1
use_ssl=0

[redis-16380]
server=10.0.0.5
port=6380
db_num=0
pwd=mgprd@reprwrdspwd~
```

| 客户端 | 地址 | 库 | 主要用途 |
|---|---|---|---|
| `Rclient_47` | `10.0.0.5:6370` | `db=1` | 按钮状态、实时行情、指令队列 `usercommand`、逐笔 String key |
| `Rclient_16380` | `10.0.0.5:6380` | `db=0` | 执行中任务 `ord$:*` / `tsk$:*` |

---

## 3. Redis 数据结构与 Key 说明

### 3.1 按钮状态

| Key | 类型 | 示例 | Value 说明 |
|---|---|---|---|
| `command_status:{type}:{code}` | String | `command_status:auto_cancel:603993` | JSON 数组：`[{"account_id": 3, "status": 1, "params": {...}}, ...]` |
| `command_status_auto_cancel_codes` | Set | - | 追踪存在 `auto_cancel` 状态的股票代码，用于过期清理 |
| `command_status_manual_buy_codes` | Set | - | 追踪存在 `manual_buy` 状态的股票代码，替代 `scan_iter` 全库扫描 |
| `command_status_auto_buy_codes` | Set | - | 追踪存在 `auto_buy`（打板策略）状态的股票代码，替代 `scan_iter` 全库扫描 |
| `SH{acc_id}StopBuy` / `SZ{acc_id}StopBuy` 或 `StopBuy:{market}:{acc_id}` | String | `SH3StopBuy` / `StopBuy:1:3` | 单个账号、单个市场的自动买入开关状态：`1/3=开启`，`2=关闭`，不存在时默认开启。兼容两种 key 格式，优先读取旧格式 |
| `stgconfig:{userid}:{category}` | Hash | `stgconfig:1001:buy` | 用户策略配置，`category ∈ {buy, sell, cancel}`，field 值为 JSON 字符串 |
| `stgconfig:{user_id}:taskid` | String | `stgconfig:1001:taskid` | 打板策略 task_id 日计数器，value 格式 `{YYYYMMDD}:{n}`，每日 0 点自动清零 |
| `stg_task:{task_id}` | String | `stg_task:100100001` | 打板策略任务快照，保存启动参数、撤单参数、账户、用户等，用于撤单界面展示和参数修改 |

`type` 取值：

- `auto_cancel`：撤单界面“关闭/开启撤单”
- `auto_sell`：持仓界面“开启/关闭卖出”
- `manual_sell`：卖出界面“自动卖/停止”
- `manual_buy`：买入界面“手动买入 / 定时定量买入”运行状态

### 3.2 指令队列

| Key | 类型 | 说明 |
|---|---|---|
| `usercommand` | List | 所有交易终端指令统一 rpush 到该列表，下游消费执行 |

### 3.3 实时行情与静态信息

| Key | 类型 | 示例 | Value 说明 |
|---|---|---|---|
| `tick:{market}:{code}` | String | `tick:2:000001` | JSON：`{"last_pr": 12.34, "total_trade_vol": 123456, "datatime": "..."}` |
| `stock_static:{market}:{code}` | String | `stock_static:1:600519` | JSON：`{"name": "贵州茅台", "up_limit": 1099.0, "down_limit": 899.0, "pre_close": 999.0}` |
| `code_type:{market}:{code}` | String | `code_type:1:600519` | 股票类型标识 |

`market`：`1=沪市`，`2=深市`。

- `tick:*` 用于持仓市值计算、账号资产刷新、卖出价格初始化。
- `stock_static:*` 用于 `/api/terminal/stock_info` 查询股票名称、涨跌停价。
- `code_type:*` 用于撤单界面展示 `code_type` 字段。

### 3.4 逐笔行情（String key）

> 说明：早期使用 Redis Stream `SZticksnap` / `SZtickstream`，当前已改为 protobuf+zlib 压缩的 String key，由 `ProtoSend_to_Redis.py` 写入。

| Key | 类型 | 示例 | Value 说明 |
|---|---|---|---|
| `List50:{market}:{code}` | String | `List50:2:000001` | `TickSnapshot` protobuf（zlib 压缩），字段含 `code`、`vol_list`、`b1vol` |
| `QxList:{market}:{code}` | String | `QxList:2:000001` | 同上，用于全息逐笔 |

`market`：`1=沪市`，`2=深市`。

### 3.5 执行中任务（Redis 16380）

| Key | 类型 | 示例 | 说明 |
|---|---|---|---|
| `ord$:{acc_id}$:{market}$:{stg_id}$:{order_id}` | String | `ord$:3$:2$:1$:100027` | 执行中订单 |
| `tsk$:{user_id}$:{stg_id}$` | String | `tsk$:3$:1$` | 执行中策略 |

---

## 4. 界面按钮逻辑与 Redis 传输指令

### 4.1 撤单界面 — “关闭/开启撤单”

- **前端按钮**：`.phase2-cancel-btn`（动态更新后）；页面首次服务端渲染时为 `.toggle-cancel-btn`
- **前端位置**：
  - 服务端初始渲染：`templates/terminal/cancel_order.html`
  - 动态增量更新与事件绑定：`templates/terminal/trading_terminal.html` 中 `updateStockCard` / `buildStockCardInnerHtml`
- **状态判断**：
  - 撤单卡片状态来自后端推送字段 `auto_cancel_status`（每个 code 对应一个 `[{account_id, status}, ...]` 数组，`status=1` 表示开启），并与本地飞行请求锁 `window._pendingButtonRequests` 合并判断。
  - 页面首次渲染时，旧模板使用 `data.canceloff` 字段：
    - `canceloff=true`：显示“开启撤单”（当前是关闭状态）
    - `canceloff=false`：显示“关闭撤单”（当前是开启状态）
  - 动态更新后统一使用 `data-isopen`：
    - `isopen=1`：显示“关闭撤单”
    - `isopen=0`：显示“开启撤单”
- **数据刷新**：
  - 最高权限用户（`permlev === 0`）通过 SSE 接口 `/api/ord-msg-inline/stream` 推送刷新。
  - 其他用户降级为每 3 秒调用 `GET /api/ord-msg-inline/poll` 轻量轮询。
  - `/api/trading-terminal/data` 主轮询不刷新撤单卡片。
- **点击行为**：
  - 取 `data-code`、`data-isopen`、`data-accounts`
  - 计算 `newOpen = currentOpen ? 0 : 1`
  - 调用 `toggleButtons('auto_cancel', code, accountIds, newOpen)`
- **请求**：

```http
POST /api/terminal/toggle_buttons
Content-Type: application/json

{
    "type": "auto_cancel",
    "code": "603993",
    "account_ids": [3, 22],
    "open": 1,
    "extra": {}
}
```

- **响应**：

```json
{"success": true, "message": "已成功切换 2 个账户", "pushed": 2}
```

- **后端处理**：`terminal/routes_command.py:api_toggle_buttons` → `terminal/button_control.py:batch_toggle_button`
- **Redis 写操作**：
  - `SET command_status:auto_cancel:603993 [...]`
  - `SADD command_status_auto_cancel_codes 603993`
  - `RPUSH usercommand {...}`
- **推送指令 JSON**：

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 3,
    "type": 3,
    "auto": 1,
    "send_time": "2026-06-15 09:30:00.123"
}
```


---

### 4.2 撤单界面 — “撤单”（按股票撤全部）

- **前端按钮**：左侧撤单卡片的 `.cancel-order-btn`
- **点击行为**：
  - 当前前端直接请求 `POST /api/terminal/cancel_by_stock` 并弹确认框。
  - 后端虽提供 `POST /api/terminal/cancel_by_stock_preview` 预览接口，但当前前端未调用。
- **请求**：

```http
POST /api/terminal/cancel_by_stock
Content-Type: application/json

{"code": "603993"}
```

- **后端处理**：`terminal/command_push.py:cancel_by_stock`
  - 查询 MongoDB `UST_Cloud.userorder`
  - 条件：`code=603993`，`side=1`，`order_state` 为 `已报/部分成交`
  - 每个有委托的账户生成一条“撤全部”指令
- **Redis 写操作**：`RPUSH usercommand {...}`
- **推送指令 JSON**（每个账户一条）：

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

---

### 4.3 买卖委托界面 — “撤单”（按单号撤单）

- **前端按钮**：`#buy-record` / `#sell-record` 中的 `.ord-cancel-btn`
- **事件绑定**：事件委托在 `#buy-record` 和 `#sell-record` 容器上
- **点击行为**：
  - 取 `data-account-id`、`data-order-id`、`data-account-name`、`data-vol`
  - 弹确认框
  - 请求：`POST /api/terminal/cancel_by_order`
- **请求**：

```http
POST /api/terminal/cancel_by_order
Content-Type: application/json

{
    "account_id": 3,
    "order_id": 100027
}
```

- **后端处理**：`terminal/command_push.py:cancel_by_order`
  - MongoDB 校验该订单仍处可撤状态
  - 生成单条撤单指令
- **Redis 写操作**：`RPUSH usercommand {...}`
- **推送指令 JSON**：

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

---

### 4.4 持仓界面

#### 4.4.1 持仓表格

- **前端位置**：右侧上半部分拆分为“昨持仓”和“今持仓”两个 Tab
  - `templates/terminal/right_top.html` 中 Tab 头部
  - `templates/terminal/trade_hold.html` 中 `#yesterday_hold` / `#today_hold`
- **Tab 顺序**：今持仓 | 昨持仓 | 账号信息 | 买委托 | 卖委托
- **默认显示**：昨持仓
- **Tab 切换**：使用 `.term-tab-header` + `.term-data-table` 通用选项卡逻辑
- **展示维度**：以 `code`（股票代码）为维度聚合展示
  - 汇总行：代码、名称、总可卖数量、总持仓数量、总市值(万)、加权成本、总盈亏
  - 展开明细：账号名称、可卖数量、持仓数量、市值(万)、成本、盈亏
  - 昨持仓汇总行额外提供“一键开启/关闭卖出”操作；明细行保留单账户“开启/关闭卖出”
  - 今持仓不显示“操作”列（今仓无法卖出）
- **昨持仓表格列**（8 列）：代码、名称、可卖数量、持仓数量、市值(万)、成本、盈亏、操作
- **今持仓表格列**（7 列）：代码、名称、可卖数量、持仓数量、市值(万)、成本、盈亏

| 字段 | 说明 |
|---|---|
| `sellable` | 当前可卖出股数（昨持仓展示/汇总） |
| `curvol` | 当前持仓量（汇总行展示总持仓） |
| `today_vol` | 今仓量，计算方式 `cur_vol - sellable_vol - frozen_vol` |
| `is_today` | 是否为今持仓：`today_vol > 0` |
| `frozen_vol` | 冻结量（原样读取） |
| `initvol` | 初始持仓量（昨仓） |
| `value` | 市值（万） |
| `profit` | 盈亏 |
| `cost` | 加权持仓成本 |

- **昨持仓 / 今持仓判定规则（可共存）**：
  - 昨持仓：只要 `initvol > 0` 即显示，展示可卖的底仓部分 `sellable`
  - 今持仓：只要 `today_vol > 0` 即显示，展示今天新买入、当前不可卖的仓位
  - 同一只股票如果今天加仓，会**同时出现在两个表格中**
  - 后端按 `code` 聚合并升序排序

- **后端处理**：`terminal/trade_hold.py:get_trade_hold_by_syslist`
  - MongoDB `UST_Cloud.userposition` 读取原始持仓
  - Redis / `SymbolDict` 读取 `last_pr` 计算市值与盈亏
  - `SymbolDict` 读取涨跌停价
  - 计算 `today_vol`、`is_today`、加权成本、汇总盈亏，并追加到返回记录中
  - 最终返回按 `code` 聚合的结构：`{code, codename, is_group, sellable, curvol, value, cost, profit, off, items: [...]}`
- **完整字段（明细 items）**：每条明细包含 `sysid`、`usr`、`code`、`codename`、`sellable`、`curvol`、`initvol`、`frozen_vol`、`today_vol`、`is_today`、`value`、`profit`、`cost`、`last_pr`、`uplimit`、`downlimit`，用于前端展示和右侧卖出表单联动
- **数据刷新**：通过 `/api/trading-terminal/data` 轮询返回 `trade_hold`，前端按聚合结构重建昨持仓/今持仓表格，并保留用户展开/折叠状态
- **与右侧卖出区联动**：点击昨持仓/今持仓**明细行**填充右侧卖出表单（股票代码、名称、涨跌停、用户下拉框、卖出参数等）；点击汇总行仅展开/折叠明细
- **过滤复选框**：仅“昨持仓”Tab 头部保留 `hold-filter-curvol`（仅显示当前量>0）；今持仓默认当前量均大于 0，不需要过滤

#### 4.4.2 “开启/关闭卖出”

- **前端按钮**：持仓表格中的 `.phase2-sell-btn`
- **状态判断**：根据 `window._buttonStatus[code].auto_sell`
  - `isopen=1`：显示“关闭卖出”
  - `isopen=0`：显示“开启卖出”
- **点击行为**：
  - 取 `data-sysid`、`data-code`、`data-isopen`
  - 计算 `newOpen = currentOpen ? 0 : 1`
  - 调用 `toggleButtons('auto_sell', stockCode, [sysid], newOpen)`
- **请求**：

```http
POST /api/terminal/toggle_buttons
Content-Type: application/json

{
    "type": "auto_sell",
    "code": "603993",
    "account_ids": [3],
    "open": 1,
    "extra": {}
}
```

- **响应**：

```json
{"success": true, "message": "已成功切换 1 个账户", "pushed": 1}
```

- **后端处理**：`button_control.batch_toggle_button`
- **Redis 写操作**：
  - `SET command_status:auto_sell:603993 [...]`
  - `RPUSH usercommand {...}`
- **推送指令 JSON**：

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 1,
    "auto": 1,
    "send_time": "2026-06-15 09:30:00.123"
}
```

#### 4.4.3 “一键开启/关闭卖出”

- **前端按钮**：`#btn-open-all-sell` / `#btn-close-all-sell`，以及每只股票汇总行上的 `.group-sell-toggle-btn`
- **前端位置**：
  - 工具栏：`templates/terminal/right_top.html` 中“昨持仓” Tab 内容上方的独立工具栏 `#yesterday-hold-toolbar`
  - 单股票汇总：`templates/terminal/trade_hold.html` 中昨持仓每个 code 汇总行的“操作”列
- **显示控制**：工具栏仅在“昨持仓” Tab 激活时显示，切换到其他 Tab 时隐藏
- **作用范围**：
  - 工具栏：当前页面上可见的昨持仓明细行（受 `hold-filter-curvol` 复选框过滤影响），且只处理 `sellable > 0` 并且当前状态与目标状态不一致的持仓
  - 汇总行按钮：该股票下所有 `sellable > 0` 的账户
- **弹窗确认**：按 `usr` 升序、再按 `code` 升序排序，展示账户、代码、名称、当前状态、目标状态明细（仅工具栏会弹窗；汇总行按钮直接执行）
- **点击行为**：
  - 工具栏：扫描 `#yesterday_hold` 中可见的 `.hold-detail-row` 里的 `.phase2-sell-btn`
  - 汇总行：收集该 code 下所有可见昨持仓明细行的 `account_id`
  - 过滤掉 `data-isopen` 已等于目标状态的行
  - 确认后调用 `toggleButtonsMulti('auto_sell', items, targetOpen)`
  - 同时对每个按钮执行乐观锁更新，并同步刷新该 code 汇总行按钮状态
- **请求**：

```http
POST /api/terminal/toggle_buttons_multi
Content-Type: application/json

{
    "type": "auto_sell",
    "open": 1,
    "items": [
        {"code": "603993", "account_id": 3},
        {"code": "000001", "account_id": 5}
    ],
    "extra": {}
}
```

- **响应**：

```json
{"success": true, "message": "已成功切换 2 条持仓", "pushed": 2}
```

- **后端处理**：`terminal/routes_command.py:api_toggle_buttons_multi` → `terminal/button_control.py:batch_toggle_buttons_multi`
- **Redis 写操作**：
  - 按 `code` 分组，通过现有 `batch_toggle_button` 更新状态
  - 对每个 `(code, account_id)` 逐条 `RPUSH usercommand {...}`
  - 与单个“开启/关闭卖出”按钮的 Redis 写入逻辑完全一致
- **推送指令 JSON**：（与 4.4.2 节单条指令格式相同，每个 account_id 一条）

```json
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 1,
    "auto": 1,
    "send_time": "2026-06-15 09:30:00.123"
}
```

---

### 4.5 卖出界面 — “自动卖/停止”

- **前端按钮**：`#auto-sell-btn`
- **状态判断**：根据 `window._buttonStatus[code].manual_sell` 是否全部 `status=1`
  - 全部开启：按钮显示“停止”
  - 否则：按钮显示“自动卖”
- **点击行为**：
  1. 读取当前卖出策略 preset，映射为 `sell_type`
     - `定时定量` → 1
     - `定时定比例` → 2
     - `低买一量` → 3
     - `委卖跟单` → 4
     - `封单下降比例` → 5
  2. 读取跟盘价、限价、限仓、参数，计算每个账户的 `vols`
  3. **启动时（`newOpen=1`）**：调用 `getSelectedSellAccountInfo()` 取当前 `sellable > 0` 的账户，调用 `toggleButtons('manual_sell', stockCode, accountIds, 1, extra)` 下发启动指令。
  4. **停止时（`newOpen=0`）**：调用 `getSelectedRunningAccountIds(stockCode)` 取当前选中范围内**所有 `status=1` 的账户（含已卖完）**，调用 `toggleButtons('manual_sell', stockCode, accountIds, 0)` 下发停止指令。避免已清仓账户因被 `sellable>0` 过滤而残留 running 状态。
- **自动卖执行中界面表现**：按钮显示“停止”时，卖出策略相关输入框（用户、跟盘价、限价、限仓、策略、数量/比例、间隔）全部禁用；点击“停止”后恢复可编辑。禁用样式由 `#sell-form input:disabled / select:disabled` 控制。
- **请求**：

```http
POST /api/terminal/toggle_buttons
Content-Type: application/json

{
    "type": "manual_sell",
    "code": "603993",
    "account_ids": [3, 22],
    "open": 1,
    "extra": {
        "sell_type": 1,
        "follow": 1,
        "price": 19.11,
        "interval_ms": 500,
        "each_vol": 1000,
        "vols": {"3": 5000, "22": 3000}
    }
}
```

> 注：`extra.price` 前端传入为元（如 `19.11`），后端 `button_control.build_button_command` 会转换为 `int(price * 100)` 即 `1911`（分）后写入 `usercommand`。

- **响应**：

```json
{"success": true, "message": "已成功切换 2 个账户", "pushed": 2}
```

- **后端处理**：`button_control.batch_toggle_button` → `build_button_command`
- **Redis 写操作**：
  - `SET command_status:manual_sell:603993 [...]`
  - `RPUSH usercommand {...}`
- **推送指令 JSON**：

```json
// sell_type=1 定时定量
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

// sell_type=2 定时定比例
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

// sell_type=3 低买一量
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 3,
    "auto": 0,
    "send_time": "2026-06-15 09:30:00.123"
}

// sell_type=4 委卖跟单
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 4,
    "auto": 0,
    "send_time": "2026-06-15 09:30:00.123"
}

// sell_type=5 封单下降比例
{
    "code": "603993",
    "account_id": 3,
    "open": 1,
    "strategy": 2,
    "type": 5,
    "auto": 0,
    "send_time": "2026-06-15 09:30:00.123"
}
```

#### 4.5.1 自动卖参数前端缓存

卖出区参数按**股票代码**维度在前端 `localStorage` 中缓存，避免切换股票或启动/停止后参数回弹到默认值。

- **缓存 Key**：`terminalSellParamCache`
- **缓存结构**：

```json
{
    "603993": {
        "sell-strategy": "1",
        "sell-follow-price": "买1",
        "sell-position-limit": "1/1",
        "sell-price-middle": "19.11",
        "sell-price-specified": "19.11",
        "sell-auto-param1": "1000",
        "sell-auto-param2": "500",
        "sell-vol-bottom": "5000",
        "sell-position-bottom": "50",
        "sell-mode": "vol",
        "sell-usr-select": "全部",
        "_ts": 1751260800000
    }
}
```

- **缓存字段**：`sell-strategy`、`sell-follow-price`、`sell-position-limit`、`sell-price-middle`、`sell-price-specified`、`sell-auto-param1`、`sell-auto-param2`、`sell-vol-bottom`、`sell-position-bottom`、`sell-mode`、`sell-usr-select`
- **写入时机**：
  1. 用户在卖出表单任何输入框/选择框触发 `input` / `change` 事件时实时写入。
  2. 点击“自动卖”启动前，若该股票已有缓存对象，会把当前表单所有显示值补全进去，防止某些字段未触发 `input` 而缺失。
  3. 用户手动切换策略时，把新策略的默认值写入缓存。
  4. 保存策略配置后，若当前有选中股票且策略匹配，把新的默认值写入缓存。
- **读取时机**：点击持仓行时，按 `stockCode` 读取缓存恢复表单；没有缓存的股票使用策略 preset 默认值。
- **设计原则**：
  - 不同股票各自保留自己的参数，互不影响。
  - 未修改过的股票使用默认参数。
  - 启动、停止操作不会清除或覆盖缓存。

#### 4.5.2 多账户持有同一股票时的自动卖处理

自动卖状态按**账户维度**管理（`command_status:manual_sell:603993` 中每个账户有自己的 `status`），但前端为了状态清晰，做了以下处理：

- **运行状态提示**：当某股票存在正在运行自动卖的账户时，在“自动卖”按钮下方显示橙色提示条，并按当前持仓分为两类：

```
当前以下账户正在执行自动卖：何晓凤
以下账户已清仓，将自动停止：苏劲、源飞1号、UST
```

  - 仍持仓且 running 的账户正常显示在第一行。
  - `sellable <= 0` 但状态仍为 running 的账户显示在第二行，提示用户这些账户即将被自动停止。

- **“全部”启动的特殊处理**：选择用户下拉框“全部”点击“自动卖”时：
  - 若部分账户已在运行：自动跳过已运行账户，弹出 `confirm` 提示用户将为哪些未运行账户启动，只向未运行账户发送启动指令。
  - 若全部账户都已在运行：弹出 `alert` 提示“账户x当前正在执行自动卖，无需重复启动”，不发送指令。

- **停止时的特殊处理**：点击“停止”时，不再按 `sellable > 0` 过滤账户，而是停止当前选中范围内**所有 `status=1` 的账户**。这样即使部分账户已经卖完（`sellable=0`），其残留的 running 状态也会被正确清除，参数输入框随之恢复可编辑。

- **按钮状态判断**：仍按当前选中范围判断。当前选中账户全部处于 `status=1` 时按钮显示“停止”，否则显示“自动卖”。

- **参数显示**：点击任意账户持仓均显示该股票最后一次修改/启动时缓存的参数（按股票维度缓存）。

- **前端兜底清理**：每次交易终端轮询更新持仓后，调用 `window.cleanupZeroHoldingAutoSell()`：
  - 检测当前选中股票下 `status=1` 但 `sellable <= 0` 的账户。
  - 自动调用 `toggleButtons('manual_sell', code, toStop, 0)` 停止，避免用户未手动点击“停止”时状态长期残留。
  - 使用 `inFlight` 集合防止同一批账户被重复发送停止请求。

- **后端兜底清理**：在 `/api/trading-terminal/data` 接口中，读取持仓后调用 `terminal.button_control.cleanup_manual_sell_zero_holding(holdings)`：
  - 对每个仍有持仓记录的股票，检查 `command_status:manual_sell:{code}`。
  - 将 `status=1` 但 `sellable <= 0` 的账户状态写为 `status=2`，保留原 `params`。
  - 向 `usercommand` 推送 `open=0` 的停止指令，确保策略机侧也能收到停止信号。
  - 已完全清仓（holdings 中已无该股票）的股票不处理，避免误清理历史状态。

---

### 4.6 卖出界面 — “手动卖”

- **前端按钮**：`#manual-sell-btn`
- **点击行为**：
  1. 收集表单：股票代码、目标用户、卖出方式（按数量/仓位）、数量/仓位百分比、指定价格
  2. 请求预览：`POST /api/terminal/manual_sell_preview`
  3. 弹确认框展示账户、可卖数量、卖出数量
  4. 确认后请求：`POST /api/terminal/manual_sell`
- **请求**：

```http
POST /api/terminal/manual_sell
Content-Type: application/json

{
    "code": "603993",
    "mode": "quantity",
    "param": 100,
    "price": 19.11,
    "target_usr": "账户1"
}
```

> 注：`target_usr` 为可选字段。传 `"全部"` 或不传时表示对当前用户可见的全部持有账户执行；传具体账户名时只对该账户执行。

- **后端处理**：`terminal/command_push.py:manual_sell`
  - 查询 MongoDB `UST_Cloud.userposition`
  - 条件：`code=603993`，`account_id` 在当前用户 syslist 中，`sellable_vol>0`；若指定 `target_usr` 则进一步按账户名过滤
  - 按数量/仓位计算每个账户卖出量
  - 每个账户生成一条手动卖指令
- **Redis 写操作**：`RPUSH usercommand {...}`
- **推送指令 JSON**（每个账户一条）：

```json
{
    "account_id": 3,
    "send_time": "2026-06-15 09:30:00.123",
    "strategy": 2,
    "type": 0,
    "auto": 0,
    "open": 1,
    "code": "603993",
    "vol": 100,
    "price": 1911
}
```

---

### 4.7 买入界面 — “自动买入管理”

- **前端位置**：`templates/terminal/user_task.html` 中 `#auto-buy-manage`
- **前端按钮**：`.auto-buy-toggle-btn`
- **状态判断**：读取 `SH{acc_id}StopBuy` / `SZ{acc_id}StopBuy` 或 `StopBuy:{market}:{acc_id}`
  - key 不存在：默认“开启”
  - value == `1` 或 `3`：显示“开启”
  - value == `2`：显示“关闭”
  - 其他：显示“未知”
- **点击行为**：
  - 当前“开启”：按钮显示“关闭”，点击后设 value=`2`，推送 `open=0`
  - 当前“关闭”：按钮显示“开启”，点击后设 value=`3`，推送 `open=1`
  - 弹确认框，按 `Enter` 等效于点击确认
- **请求（读取状态）**：

```http
GET /api/terminal/auto_buy_status
# 后端同时注册了 POST，实际前端使用 GET
```

- **请求（切换状态）**：

```http
POST /api/terminal/auto_buy_toggle
Content-Type: application/json

{
    "account_id": 3,
    "market": 1,
    "open": 0
}
```

- **后端处理**：`terminal/user_task.py`
  - `get_auto_buy_status(user_syslist)`：按当前用户 `syslist` 过滤可见账号，pipeline 读取 `SH/SZ{acc_id}StopBuy` 与 `StopBuy:{market}:{acc_id}`，旧格式优先
  - `toggle_auto_buy(account_id, market, open)`：同时设置两种 Redis key 并推送 `usercommand`
- **Redis 写操作**：
  - `SET SH{acc_id}StopBuy {value}` / `SET SZ{acc_id}StopBuy {value}`
  - `SET StopBuy:{market}:{acc_id} {value}`
  - `RPUSH usercommand {...}`
- **推送指令 JSON**：

```json
{
    "account_id": 3,
    "send_time": "2026-06-26 11:20:52.987",
    "strategy": 1,
    "type": 10,
    "auto": 1,
    "open": 0,
    "market": 1
}
```

- **一键批量操作**：`templates/terminal/user_task.html` 中 `#auto-buy-manage` 顶部提供 4 个按钮
  - 一键开启上海 / 一键关闭上海 / 一键开启深圳 / 一键关闭深圳
  - 点击后弹确认框，列出所有受影响账户
- **请求（批量切换）**：

```http
POST /api/terminal/auto_buy_batch_toggle
Content-Type: application/json

{
    "market": 1,
    "open": 0,
    "account_ids": [3, 22, 33]
}
```

- `account_ids` 可选；不传则操作当前用户所有可见账户
- **后端处理**：`terminal/user_task.py::batch_toggle_auto_buy()`
  - 为每个账户同时 `SET SH/SZ{acc_id}StopBuy {value}` 与 `SET StopBuy:{market}:{acc_id} {value}`（开启=3，关闭=2）
  - 向 `usercommand` 只 push **一条聚合指令**，包含 `account_ids`
- **批量推送指令 JSON**：

```json
{
    "account_id": 3,
    "send_time": "2026-07-08 15:17:01.123",
    "strategy": 1,
    "type": 10,
    "auto": 1,
    "open": 0,
    "market": 1,
    "account_ids": [3, 22, 33]
}
```

- **消息列表聚合**：`MsgList/msg_list.py` 识别 `account_ids` 后，将账户名用 `、` 连接，聚合为一条消息展示，例如：
  - `账户A、账户B、账户C 点击“关闭自动买入(上海)”`

---

### 4.8 买入界面 — “手动买入 / 定时定量买入”

- **前端位置**：`templates/terminal/user_task.html` 中定价买入区域，以及 `templates/terminal/trading_terminal.html` 中的 JS 交互
- **后端路由**：
  - `/api/terminal/manual_buy_preview`：`terminal/routes_command.py:948`
  - `/api/terminal/manual_buy`：`terminal/routes_command.py:999`
  - `/api/terminal/fix_time_buy_preview`：`terminal/routes_command.py:1108`
  - `/api/terminal/manual_buy_status`：`terminal/routes_command.py:1057`

#### 数据来源

- `/api/terminal/stock_info`：股票名称、涨停价、跌停价、最新价、市场
  - 读取 Redis `stock_static:{market}:{code}` 与 `tick:{market}:{code}`
- `/api/terminal/account_cash`：当前用户可见账户的可用资金（万元）
  - 读取 MongoDB `UST_Cloud.userasset`
- `/api/terminal/manual_buy_preview` / `/api/terminal/fix_time_buy_preview`：按金额（万）÷ 价格 计算每个账户可买入股数，向下取整到百位
- `/api/terminal/manual_buy_status`：查询 `command_status:manual_buy:code` 中各账户的运行状态

#### 参数说明

| 参数 | 类型 | 说明 |
|---|---|---|
| `code` | str | 股票代码，6 位字符串 |
| `price` | float | 买入价格（元），后端转换为分 |
| `amount_map` | dict | `{account_id: amount_wan}`，每个账户投入的金额（万元） |
| `name` | str | 股票名称，手动买入时携带 |
| `each_vol` | int | 定时定量买入每笔数量 |
| `interval_ms` | int | 定时定量买入间隔毫秒 |
| `follow` | int | 跟盘档位（买 1~买 10） |

#### 手动买入指令 JSON

```json
{
    "account_id": 3,
    "send_time": "2026-07-16 09:34:25.873",
    "strategy": 1,
    "type": 1,
    "auto": 0,
    "open": 1,
    "code": "603993",
    "name": "股票名称",
    "vol": 1000,
    "price": 1911
}
```

- 构造：`terminal/command_push.py:134 _build_manual_buy_msg`
- `type=1` 表示手动买入（`PRICED_BUY_TYPE['Hand']`）

#### 定时定量买入指令 JSON

```json
{
    "account_id": 3,
    "send_time": "2026-07-16 09:34:25.873",
    "strategy": 1,
    "type": 2,
    "auto": 0,
    "open": 1,
    "code": "603993",
    "vol": 100000,
    "price": 1000,
    "each_vol": 2000,
    "interval_ms": 3000,
    "follow": 1
}
```

- 构造：`terminal/command_push.py:150 _build_fix_time_buy_msg`
- `type=2` 表示定时定量买入（`PRICED_BUY_TYPE['FixTimeBuy']`）

#### 状态持久化

- 手动买入 / 定时定量买入的运行状态保存在 `command_status:manual_buy:code`
- 默认 `status=2`（关闭）
- 与 `manual_sell` 共用 `build_button_command` 构造 `usercommand` 指令

#### 前端状态缓存

- 定价买入卡片状态保存到 `localStorage`：`priced_buy_state`
- 切换买入类别（手动买入 / 定时定量买入）时恢复对应表单

---

### 4.9 全息盘口弹窗

- **前端位置**：撤单卡片上的 `.hologram-btn`，点击后弹出 `#hologram-modal`
- **后端路由**：`/api/hologram/data`（`terminal/routes_ord_msg_inline.py:277`）
- **数据来源**：
  - 调用 `get_ord_msg_inline_by_syslist()` 获取完整撤单界面数据
  - 由于 `include_qx=True`（默认），返回的 `QxList` 包含完整全息逐笔数据，底层从 Redis String key `QxList:{market}:{code}` 读取
- **请求**：

```http
POST /api/hologram/data
Content-Type: application/json

{"stock_code": "603993"}
```

- **响应**：

```json
{
    "success": true,
    "ord_info": {
        "name": "股票名称",
        "code_type": "0",
        "canceloff": false,
        "UsrList": {...},
        "List50": [...],
        "QxList": [...],
        "b1vol": 100,
        "remaining": 50,
        "up_limit": 12.34,
        "down_limit": 11.11
    }
}
```

- **前端刷新**：弹窗打开后每秒轮询一次 `/api/hologram/data`，动态更新全息列表与剩手

### 4.9.1 撤单卡片策略参数展示与编辑

- **前端位置**：`templates/terminal/cancel_order.html` 中 `.strategy-params`
- **触发条件**：该股票存在由打板策略生成的可撤买入委托（Redis `ord2:*` 中 `side=1` 且 `cancelable=True`），且 `task_id > 0`
- **展示字段**：
  - 防爆头（`b1vol_enable` / `b1vol_sec` / `b1vol_wan`）
  - r1r2（`r1r2_enable` / `r1r2_wan` / `r1r2_extreme`）
  - 买一量下降比例（`b1vol_drop_enable` / `b1vol_drop` / `b1vol_drop_extreme`）
  - 成交撤单（`deal_enable` / `deal_sec`）
  - 总封单量（`totalvol_enable` / `totalvol_wan` / `totalvol_sec`）
  - 大额卖单（`bigsell_enable` / `big_sell_sec` / `big_sell_wan` / `big_sell_front_wan` / `big_sell_vol`）
- **数据来源**：`terminal/ord_msg_inline.py` 从 Redis `stg_task:{task_id}` 读取任务快照，合并到后端响应的 `task_params` 字段
- **修改按钮**：`.save-task-params-btn`（仅当用户拥有 `btn.manual_buy` 权限时显示）
- **请求**：

```http
POST /api/terminal/update_task_params
Content-Type: application/json

{
    "task_id": 100100001,
    "params": {
        "b1vol_enable": 1,
        "b1vol_sec": 1200,
        "b1vol_wan": 50,
        "r1r2_enable": 0,
        ...
    }
}
```

- **后端处理**：`terminal/routes_command.py:api_update_task_params` → `terminal/button_control.py:update_task_params`
  1. 从 `stg_task:{task_id}` 读取原快照，校验 `user_id` 防止跨用户修改
  2. 仅更新传入的撤单参数字段，保留买入参数不变
  3. 同步更新 `command_status:auto_buy:{code}` 中所有共享该 `task_id` 账户的 `params`
  4. 推送 `strategy=4, type=1, auto=1` 的 `usercommand` 通知下游参数变更
- **Redis 写操作**：
  - `SET stg_task:{task_id} {...}`
  - `SET command_status:auto_buy:{code} [...]`
  - `RPUSH usercommand {...}`
- **参数更新指令 JSON**：

```json
{
    "code": "002548",
    "account_id": 3,
    "open": 1,
    "strategy": 4,
    "type": 1,
    "auto": 1,
    "task_id": 100100001,
    "b1vol_enable": 1,
    "b1vol_sec": 1200,
    "b1vol": 5000,
    "send_time": "2026-08-11 09:30:00.123",
    ...
}
```

- **只读查询**：`/api/terminal/get_task_params`
  - 请求：`{"task_id": 100100001}`
  - 返回：`{"success": true, "data": {...}}`
  - 后端读取 `stg_task:{task_id}`，并校验 `user_id`

### 4.10 打板策略（auto_buy）

- **前端位置**：`templates/terminal/user_task.html` 中 `#board-strategy`；交互逻辑在 `templates/terminal/trading_terminal.html` `initBoardBuy()`
- **前端模板类名**：`.board-buy-box`、`.board-buy-box-start`、`.board-buy-box-delete`、`.board-buy-strategy`、`.board-buy-amount`、`.board-buy-cb`、`.board-buy-amt` 等
- **策略类型**：
  - `buy1_vol`（买一量）→ 后端 `board_type=1`
  - `sweep_board`（压单扫板）→ 后端 `board_type=2`
- **输入参数**：
  - 买入金额（万股）：`.board-buy-amount`
  - 每个账户投入金额（万）：`.board-buy-amt`
  - 撤单参数：防爆头、r1r2、买一量下降比例、成交撤单、总封单量、大额卖单
- **状态持久化**：`command_status:auto_buy:{code}`
  - 默认 `status=2`（关闭）
  - 创建卡片时 `status=3`（创建态）
  - 启动后 `status=1`（运行中），`params` 保存完整启动参数与撤单参数
  - 删除后 `status=4`（删除态）
- **创建卡片**：输入 6 位代码后调用 `/api/terminal/create_strategy_card`

```http
POST /api/terminal/create_strategy_card
Content-Type: application/json

{"type": "auto_buy", "code": "002548"}
```

- 后端返回：`{success, data: {code, name, uplimit, downlimit, last_pr, market}, button_status}`
- 后端行为：
  1. 读取 `stock_static:{market}:{code}` 与 `tick:{market}:{code}`
  2. 调用 `batch_create_button_status('auto_buy', code, user_syslist)` 将所有可见账户置为 `status=3`
  3. 将 code 加入 `command_status_auto_buy_codes` 活跃集合
- **启动 / 停止**：点击 `.board-buy-box-start`
  - 启动：收集参数后调用 `/api/terminal/toggle_buttons`
  - 停止：同样调用 `/api/terminal/toggle_buttons`，`open=0`
- **启动请求示例**：

```http
POST /api/terminal/toggle_buttons
Content-Type: application/json

{
    "type": "auto_buy",
    "code": "002548",
    "account_ids": [3, 22],
    "open": 1,
    "extra": {
        "board_type": 1,
        "str_vol": 100,
        "uplimit": 10.0,
        "amount_map": {"3": 50, "22": 30},
        "b1vol_enable": 1,
        "b1vol_sec": 5,
        "b1vol_wan": 50,
        "r1r2_enable": 0,
        ...
    }
}
```

- **后端处理**：`button_control.batch_toggle_button` → `build_button_command('auto_buy', ...)`
  - 生成唯一 `task_id = {user_id}{n:05d}`，通过 Redis Lua 脚本写入 `stgconfig:{user_id}:taskid`
  - 保存任务快照到 `stg_task:{task_id}`
  - 将金额（万）按涨停价换算为股数：`floor(金额×10000÷涨停价÷100)×100`
  - 撤单参数中的“万”同样按涨停价换算为股数
- **Redis 写操作**：
  - `SET command_status:auto_buy:002548 [...]`
  - `SET stg_task:{task_id} {...}`
  - `SET stgconfig:{user_id}:taskid {YYYYMMDD}:{n}`
  - `RPUSH usercommand {...}`
- **推送指令 JSON**：

```json
{
    "code": "002548",
    "account_id": 3,
    "open": 1,
    "strategy": 1,
    "type": 1,
    "auto": 1,
    "str_vol": 100,
    "buyvol": 50000,
    "task_id": 100100001,
    "b1vol_enable": 1,
    "b1vol_sec": 5,
    "b1vol": 50000,
    "send_time": "2026-08-11 09:30:00.123"
}
```

- **运行状态查询**：`/api/terminal/auto_buy_board_status`
  - 请求：`{"code": "002548"}`
  - 返回：`{success, data: [{account_id, status, params}, ...]}`
- **前端状态恢复**：从 `localStorage` key `board_buy_state` 恢复卡片、参数、折叠状态；运行中卡片以 Redis `button_status` 为准回填参数
- **已报单自动清理**：主轮询检测到该股票存在可撤买入委托时，调用 `/api/terminal/mark_strategy_ordered` 清理卡片

---

### 4.11 定价买入策略卡片（manual_buy）

- **前端位置**：`templates/terminal/user_task.html` 中 `#manual-buy`；交互逻辑在 `templates/terminal/trading_terminal.html` `initPricedBuy()`
- **前端模板类名**：`.priced-buy-box`、`.priced-buy-box-confirm`、`.priced-buy-box-delete`、`.priced-buy-strategy`、`.priced-buy-timed-price`、`.priced-buy-hand-price`、`.priced-buy-timed-vol`、`.priced-buy-timed-ms`、`.priced-buy-follow`、`.priced-buy-cb`、`.priced-buy-amt` 等
- **策略类型**：
  - `hand`（手动买入）→ 后端 `buy_type=1`
  - `fix_time`（定时定量买入）→ 后端 `buy_type=2`
- **输入参数**：
  - 价格（元）：手动买入或定时定量买入价格
  - 定时定量：每笔数量（股）、间隔（毫秒）、跟盘档位（卖1~卖10）
  - 每个账户投入金额（万）：`.priced-buy-amt`
- **状态持久化**：`command_status:manual_buy:{code}`
  - 默认 `status=2`（关闭）
  - 创建卡片时 `status=3`（创建态）
  - 启动后 `status=1`（运行中），`params` 保存 `buy_type`、价格、股数、间隔等
  - 删除后 `status=4`（删除态）
- **创建卡片**：输入 6 位代码后调用 `/api/terminal/create_strategy_card`

```http
POST /api/terminal/create_strategy_card
Content-Type: application/json

{"type": "manual_buy", "code": "600519"}
```

- **确认 / 停止**：点击 `.priced-buy-box-confirm`
  - 手动买入：直接调用 `/api/terminal/manual_buy`
  - 定时定量买入：先调用 `/api/terminal/manual_buy_preview` 预览股数，再调用 `/api/terminal/toggle_buttons` 启动/停止
- **定时定量启动请求示例**：

```http
POST /api/terminal/toggle_buttons
Content-Type: application/json

{
    "type": "manual_buy",
    "code": "600519",
    "account_ids": [3, 22],
    "open": 1,
    "extra": {
        "buy_type": 2,
        "follow": 1,
        "price": 1500.0,
        "each_vol": 2000,
        "interval_ms": 3000,
        "vols": {"3": 100000, "22": 50000}
    }
}
```

- **后端处理**：`button_control.batch_toggle_button` → `build_button_command('manual_buy', ...)`
- **Redis 写操作**：
  - `SET command_status:manual_buy:600519 [...]`
  - `RPUSH usercommand {...}`
- **定时定量买入指令 JSON**：

```json
{
    "code": "600519",
    "account_id": 3,
    "open": 1,
    "strategy": 1,
    "type": 2,
    "auto": 0,
    "follow": 1,
    "price": 150000,
    "vol": 100000,
    "each_vol": 2000,
    "interval_ms": 3000,
    "send_time": "2026-08-11 09:30:00.123"
}
```

- **手动买入直接执行**：`/api/terminal/manual_buy`

```http
POST /api/terminal/manual_buy
Content-Type: application/json

{
    "code": "600519",
    "name": "贵州茅台",
    "price": 1500.0,
    "amount_map": {"3": 100, "22": 50}
}
```

- 后端：`command_push.manual_buy` 按金额÷价格计算股数，向下取整到百位，构造 `type=1` 手动买入指令
- **预览接口**：
  - `/api/terminal/manual_buy_preview`：按金额计算每个账户买入股数
  - `/api/terminal/fix_time_buy_preview`：返回 `{account_id: vol}`
- **运行状态查询**：`/api/terminal/manual_buy_status`
  - 请求：`{"code": "600519"}`
  - 返回：`{success, data: [{account_id, status, params}, ...]}`
- **前端状态恢复**：从 `localStorage` key `priced_buy_state` 恢复卡片、参数、折叠状态；运行中卡片以 Redis `button_status` 为准回填参数

---

### 4.12 策略卡片生命周期管理

针对 `manual_buy` 与 `auto_buy` 策略卡片，提供完整生命周期接口：

#### 4.12.1 创建策略卡片

- **请求**：`POST /api/terminal/create_button_status`

```http
POST /api/terminal/create_button_status
Content-Type: application/json

{
    "type": "manual_buy",
    "code": "600519",
    "account_ids": [3, 22, 33]
}
```

- **后端**：`button_control.batch_create_button_status`
  - 将指定账户状态置为 `status=3`（创建态），`params=None`
  - 已存在记录的账户会被重置为创建态并清空 `params`
  - 买入策略卡片加入活跃集合
- **Redis 写操作**：`SET command_status:manual_buy:600519 [...]`、`SADD command_status_manual_buy_codes 600519`

#### 4.12.2 删除策略卡片

- **请求**：`POST /api/terminal/delete_button_status`

```http
POST /api/terminal/delete_button_status
Content-Type: application/json

{
    "type": "auto_buy",
    "code": "002548",
    "account_ids": [3, 22]
}
```

- **后端**：`button_control.batch_delete_button_status`
  - 只修改当前 key 中实际存在的账户，状态置为 `status=4`（删除态）
  - 保留原 `params`
  - 若删除后全部账户均为删除态，则清理 key 并移出活跃集合
- **Redis 写操作**：`SET command_status:auto_buy:002548 [...]` 或 `DEL command_status:auto_buy:002548`、`SREM command_status_auto_buy_codes 002548`

#### 4.12.3 重置已删除卡片

- **请求**：`POST /api/terminal/reset_ended_button_status`

```http
POST /api/terminal/reset_ended_button_status
Content-Type: application/json

{
    "type": "manual_buy",
    "code": "002548",
    "account_ids": [3]
}
```

- **后端**：`button_control.batch_reset_ended_button_status`
  - 将 `status=4` 的账户重置为 `status=3`（创建态），`params=None`
  - 用于重新输入代码创建卡片后恢复被删除的状态

#### 4.12.4 标记策略已报单

- **请求**：`POST /api/terminal/mark_strategy_ordered`

```http
POST /api/terminal/mark_strategy_ordered
Content-Type: application/json

{
    "type": "auto_buy",
    "code": "002548",
    "account_ids": [3, 22]
}
```

- **后端**：`button_control.cleanup_strategy_after_ordered`
  - 直接删除 Redis key `command_status:{type}:{code}`
  - 从活跃集合中移除 code
  - 幂等，重复调用无影响
- **触发场景**：
  - 主轮询 `/api/trading-terminal/data` 检测到该股票存在可撤买入委托时自动调用
  - 前端运行中卡片检测到已报单后调用
- **Redis 写操作**：`DEL command_status:auto_buy:002548`、`SREM command_status_auto_buy_codes 002548`

---

### 4.13 策略配置 API

- **前端位置**：`templates/terminal/modify_config.html` 中策略配置弹窗
- **读取接口**：`GET /api/terminal/strategy_config`
  - 后端：`user_config.get_all_strategy_configs_with_defaults(userid)`
  - 从 Redis Hash `stgconfig:{userid}:{buy|sell|cancel}` 读取，缺失时补全默认结构
- **保存接口**：`POST /api/terminal/strategy_config`

```http
POST /api/terminal/strategy_config
Content-Type: application/json

{
    "buy": {
        "defaultCategory": "board",
        "board": {
            "defaultId": "1",
            "presets": [
                {"id": "1", "name": "买一量", "type": "buy1_vol", "str_vol": 100, ...},
                {"id": "2", "name": "压单扫板", "type": "sweep_board", "str_vol": 100, ...}
            ]
        },
        "priced": {
            "defaultId": "1",
            "presets": [
                {"id": "1", "name": "手动买入", "type": "hand", "priceType": "up_limit"},
                {"id": "2", "name": "定时定量买入", "type": "fix_time", "follow": 1, ...}
            ]
        }
    },
    "sell": {
        "defaultId": "1",
        "presets": [...]
    },
    "cancel": {
        "defaultId": "",
        "presets": []
    }
}
```

- **后端校验**：`routes_command._validate_strategy_config`
  - `buy.defaultCategory` 必须是 `board` 或 `priced`
  - `presets` 必须是数组，每个 preset 必须有 `id`、`name`
  - `sell` / `cancel` 的 `defaultId` 必须是字符串
  - `presets` 中的 `accounts`、`accountChecked` 等字段若存在，必须为对象
- **后端持久化**：`user_config.set_strategy_config`
  - 将每个顶层字段序列化为 JSON 字符串，写入 Redis Hash
- **Redis 写操作**：`HSET stgconfig:{userid}:{category} field value`

---

### 4.14 撤单界面轻量轮询接口

由于 SSE 长连接仅对最高权限用户（`permlev === 0`）开放，普通用户通过轻量轮询获取撤单界面数据。

- **接口**：`GET /api/ord-msg-inline/poll`
- **后端**：`terminal/routes_ord_msg_inline.py:api_ord_msg_inline_poll`
- **数据格式**：与 SSE 一致，但默认 `include_qx=False`（不含完整全息逐笔 `QxList`），含 `auto_cancel` 按钮状态。
- **前端行为**：`templates/terminal/trading_terminal.html` 中每 3 秒轮询一次。
- **缓存刷新**：轮询时同样会刷新全息 QxList 内存缓存，保证非最高权限用户点击全息盘口时也能命中缓存。

---

### 4.15 其他界面元素

#### 过滤复选框

- **持仓过滤**：`right_top.html` 中 `hold-filter-curvol`，仅“昨持仓”Tab 有效，控制是否只显示 `curvol > 0` 的持仓。
- **买委托过滤**：`buy-filter-cancelable`，控制是否只显示可撤买委托。
- **卖委托过滤**：`sell-filter-cancelable`，控制是否只显示可撤卖委托。

#### 买入任务管理占位 Tab

`templates/terminal/user_task.html` 中存在两个尚未实现功能的占位 Tab：

- **类型**（`stock-type-manage`）
- **资金**（`fund-transfer`）

当前页面显示“功能待开发”。

#### 撤单延迟监控诊断页面

- **路由**：`GET /terminal/cancel-latency-monitor`
- **后端**：`terminal/routes_ord_msg_inline.py:cancel_latency_monitor`
- **说明**：用于诊断撤单数据延迟，当前对应模板文件 `templates/terminal/cancel_latency_monitor.html` 尚未创建。

---

## 5. 指令字段规范

| 字段 | 类型 | 取值 | 说明 |
|---|---|---|---|
| `strategy` | int | `1/2/3/4` | `1=买`, `2=卖`, `3=撤`, `4=打板策略参数更新` |
| `type` | int | `0/1/2/3/4/5/10/11` | 撤单：`1=撤单一`, `2=撤全部`；卖出：`0=手动卖`, `1=定时定量`, `2=定时定比例`, `3=低买一量`, `4=委卖跟单`, `5=封单下降比例`；买入（直接执行）：`1=手动买入`, `2=定时定量买入`；买入任务管理：`10=管理自动买入`, `11=管理股票类型`；打板策略参数更新：`1` |
| `auto` | int | `0/1` | `0=直接执行/手动指令`, `1=按钮状态切换/自动策略` |
| `open` | int | `0/1` | 所有指令均携带：`0=关闭/无效`, `1=开启/执行` |
| `account_id` | int | - | 账户 ID（sysid） |
| `code` | str | - | 股票代码，统一补零为 6 位字符串，如 `"000001"`、`"603993"` |
| `order_id` | int | - | 撤单时指定的 MongoDB `userorder.order_id` |
| `vol` | int | - | 卖出/买入股数 |
| `price` | int | - | 卖出价格/限价/买入限价，统一转换为分，例如 `19.11` 元 → `1911` |
| `follow` | int | `1~10` | 自动卖/定时定量买入跟盘档位（买 1~买 10 / 卖 1~卖 10） |
| `interval_ms` | int | >0 | 定时卖/定时定量买入间隔毫秒 |
| `each_vol` | int | >0 | 定时定量每笔数量 |
| `ratio` | int | `1~100` | 定时定比例持仓比例 / 封单下降比例 |
| `task_id` | int | - | 打板策略唯一任务 ID，格式 `{user_id}{n:05d}` |
| `board_type` | int | `1/2` | 打板策略类型：`1=买一量`, `2=压单扫板` |
| `str_vol` | int | - | 打板策略触发阈值（万股） |
| `buyvol` | int | - | 打板策略实际买入股数（按金额和涨停价换算） |
| `amount_map` | dict | - | 打板策略各账户投入金额（万），`{account_id: amount_wan}` |
| `b1vol_enable` / `b1vol_sec` / `b1vol` | int | - | 防爆头撤单：启用、持续秒数、触发股数 |
| `r1r2_enable` / `r1r2_wan` / `r1r2_vol` | float/int | - | r1r2 撤单：启用、订单前金额（万）、极端值股数 |
| `b1vol_drop_enable` / `b1vol_drop` / `b1vol_drop_vol` | int | - | 买一量下降比例撤单：启用、下降百分比、触发股数 |
| `deal_enable` / `deal_sec` | int | - | 成交撤单：启用、延迟秒数 |
| `totalvol_enable` / `totalvol` / `totalvol_sec` | int | - | 总封单量撤单：启用、触发股数、持续秒数 |
| `bigsell_enable` / `bigsell_sec` / `bigsell_vol` / `bigsell_ahead` | int | - | 大额卖单撤单：启用、持续秒数、触发股数、前置股数 |
| `market` | int | `1/2` | 自动买入管理：`1=上海`, `2=深圳` |
| `account_ids` | list | - | 批量自动买入管理时聚合的账户列表 |
| `send_time` | str | - | 毫秒级时间字符串，如 `2026-08-11 09:30:00.123` |

> 注：`terminal/command_push.py` 中的 `SELL_TYPE_DICT` 当前只定义到 `3`（手动卖、定时定量、定时定比例、低买一量），未包含 `4=委卖跟单`、`5=封单下降比例`。若后续需要在 `command_push.py` 中做日志/解析，请同步补充。

---

## 6. 界面数据来源

| 界面 | 数据源 | 说明 |
|---|---|---|
| 撤单界面 | MongoDB `UST_Cloud.userorder` + Redis String key `List50:{market}:{code}` / `QxList:{market}:{code}` | 只展示有可撤买入委托（`side=1`, `cancelable=True`）且委托价 ≥ 涨停价-0.01 的股票 |
| 全息盘口 | MongoDB `UST_Cloud.userorder` + Redis String key `List50:{market}:{code}` / `QxList:{market}:{code}` | 弹窗展示完整 `QxList`、`List50`、剩手 |
| 买委托 | MongoDB `UST_Cloud.userorder` | `side=1` |
| 卖委托 | MongoDB `UST_Cloud.userorder` | `side=2` |
| 持仓 | Redis `pos2:*` + MongoDB `UST_Cloud.userposition` + Redis `tick:*` / `SymbolDict` | 优先使用 Redis `pos2:{market}:{acc_id}:{code}`；同 `acc_id` 与 Mongo 重复时以 Redis 为准；用 `last_pr` 计算市值与盈亏 |
| 账号资产 | Redis `ast2:*` + MongoDB `UST_Cloud.userasset` | 优先使用 Redis `ast2:{market}:{acc_id}`；同 `acc_id` 与 Mongo 重复时以 Redis 为准；按市场（沪/深）汇总 |
| 自动买入管理 | Redis `SH{acc_id}StopBuy` / `SZ{acc_id}StopBuy` 或 `StopBuy:{market}:{acc_id}` | 1/3=开启，2=关闭；兼容两种格式，写入时同时更新 |
| 手动买入 / 定时定量买入 | MongoDB `UST_Cloud.userasset` + Redis `stock_static:*` / `tick:*` | 按金额计算股数，价格转为分后写入 `usercommand` |
| 打板策略 | Redis `command_status:auto_buy:*` + `stg_task:*` + `ord2:*` | 启动参数持久化、任务快照、撤单界面展示与编辑 |
| 定价买入策略卡片 | Redis `command_status:manual_buy:*` | 手动买入/定时定量买入运行状态持久化 |
| 策略配置 | Redis Hash `stgconfig:{userid}:{buy\|sell\|cancel}` | 用户维度买入/卖出/撤单策略预设持久化 |
| 消息列表 | Redis `usercommand` list（最近 200 条） | `MsgList/msg_list.py` 反向解析按钮点击事件，按 `syslist` 过滤 |
| 执行中任务 | Redis 16380 `ord$:*` / `tsk$:*` | 订单：`cancelable=1`；策略：`type=1&status=1` |
| 股票信息查询 | Redis `stock_static:*` + `tick:*` | `/api/terminal/stock_info` 返回名称、涨跌停、最新价、市场 |
| 账户可用资金 | Redis `ast2:*` + MongoDB `UST_Cloud.userasset` | `/api/terminal/account_cash` 返回各市场可用资金（万元）；同 `acc_id` 与 Mongo 重复时以 Redis 为准 |

---

## 7. 注意事项

1. **指令出口唯一**：所有交易终端写指令最终都通过 `Rclient_47.rpush('usercommand', JSON)` 下发，不存在其他写入通道。
2. **状态持久化**：按钮状态保存在 Redis `command_status:*`，服务端重启后状态不丢失；自动买入状态保存在 `SH/SZ{acc_id}StopBuy` 与 `StopBuy:{market}:{acc_id}`，两种格式同时写入。
3. **按钮状态默认值**（`command_status:{type}:{code}` 中 `status` 字段，1=开启/运行中，2=关闭/停止）：
   - `auto_cancel`、`auto_sell`：Redis key 不存在时默认 `status=1`（开启）
   - `manual_sell`、`manual_buy`：Redis key 不存在时默认 `status=2`（关闭）
4. **飞行请求防闪回机制**：前端点击按钮后通过 `window._pendingButtonRequests` 计数跟踪未完成请求，主轮询在请求飞行中不覆盖按钮状态，避免状态闪回旧值。
5. **页面入口**：
   - `templates/index.html`：主监控页内嵌交易终端，二期按钮功能完整。
   - 交易终端 UI 统一由 `templates/terminal/trading_terminal.html` 提供，独立窗口/模块通过 `templates/modules/trading_terminal.html` iframe 嵌入主页面。
6. **持仓昨仓/今仓可共存**：
   - 昨持仓判定：`initvol > 0`
   - 今持仓判定：`today_vol = max(0, cur_vol - sellable_vol - frozen_vol) > 0`
   - 同一只股票若今天加仓，会同时出现在两个表格中。
7. **手动卖路径**：当前交易终端手动卖统一调用 `/api/terminal/manual_sell_preview` + `/api/terminal/manual_sell`。历史遗留的 `/api/manual-sell` 调用函数已清理。
8. **撤单界面数据刷新**：
   - MongoDB 可撤单数据由后台线程每秒刷新到内存缓存。
   - 仅当存在委托价 ≥ 涨停价-0.01 的可撤买入委托时，该股票才会在撤单界面展示。
   - 逐笔数据从 Redis String key `List50:{market}:{code}` / `QxList:{market}:{code}` 读取并缓存，缓存 10 秒 TTL。
   - 最高权限用户（`permlev === 0`）使用 SSE `/api/ord-msg-inline/stream` 推送；其他用户降级为每 3 秒调用 `GET /api/ord-msg-inline/poll` 轻量轮询。
9. **`price` 字段整数化**：买入/卖出相关指令（手动卖、定时定量、定时定比例、手动买入、定时定量买入）中的 `price` 统一以“分”为单位的整数写入 `usercommand`，例如 `19.11` 元转换为 `1911`。
10. **`open` 字段统一**：自本次更新后，所有写入 `usercommand` 的指令均携带 `open` 字段。直接执行类指令（撤单、手动卖、手动买入）固定为 `open=1`；按钮状态切换类指令根据用户操作取 `0` 或 `1`。
11. **`code` 字段统一**：所有写入 `usercommand` 的指令中，`code` 均通过 `str(code).zfill(6)` 统一补零为 6 位字符串，确保下游处理格式一致。
12. **MongoDB 索引**：`terminal/ord_msg_inline.py` 启动时会自动为 `UST_Cloud.userorder` 创建 `cancelable` 和 `(account_id, cancelable)` 索引（幂等）。
13. **用户可见账户配置**：`/update-user-config` 接口用于更新当前用户的 `syslist`，影响所有交易终端数据的账户过滤范围。
14. **策略卡片状态语义**：`command_status:*` 中 `status` 字段：`1=运行中/开启`，`2=停止/关闭`，`3=创建态`，`4=删除态`。
15. **买入策略活跃集合**：`manual_buy` / `auto_buy` 使用 `command_status_manual_buy_codes` / `command_status_auto_buy_codes` 活跃集合，避免主轮询时 `scan_iter` 全库扫描。
16. **打板策略 task_id 生成**：通过 Redis Lua 脚本按天计数，格式 `{user_id}{n:05d}`，例如 `user_id=1001` 当天第一条任务为 `100100001`。
17. **撤单界面策略参数编辑**：仅对由打板策略生成的可撤买入委托展示，参数修改通过 `strategy=4, type=1, auto=1` 的 `usercommand` 通知下游，不直接撤单。
18. **独立窗口状态同步**：交易终端支持在新窗口打开，主页面通过 `localStorage` / `BroadcastChannel` 检测独立窗口状态并禁用交互，关闭后自动恢复。
19. **前端权限资源**：交易终端按钮权限包括 `btn.manual_buy`、`btn.auto_buy`、`btn.priced_buy`、`btn.manual_sell`、`btn.auto_sell`、`btn.auto_cancel`、`btn.batch_cancel`，由 `utils/user_config.py` 默认规则初始化并持久化到 MongoDB。注意：`btn.auto_buy` 当前与 `btn.manual_buy` 合并使用；`.priced-buy-box-confirm` 前端映射为 `btn.priced_buy`，但后端实际校验 `btn.manual_buy`；`btn.batch_cancel` 当前未在前后端引用。
20. **主数据轮询间隔**：`templates/terminal/trading_terminal.html` 中 `/api/trading-terminal/data` 主轮询实际为 1.5 秒一次，非 1 秒。

---

## 8. 消息列表颜色解析逻辑

消息列表数据来源于 Redis `usercommand` list。`MsgList/msg_list.py` 读取最近 200 条指令，反向解析成“`{账户名} {代码/市场} 点击“{动作}”`”形式的文本，并根据以下规则给每条消息打上 `type` 标签，前端再映射为对应颜色：

| `type` | 前端颜色 | 判定规则 | 示例场景 |
|---|---|---|---|
| `info` | 蓝色 `bg-primary/10 text-primary` | `auto == 0` 且 `strategy ∈ {2, 3}`（立即执行的撤单/卖出指令） | 撤全部、按单号撤单、手动卖 |
| `success` | 绿色 `bg-success/10 text-success` | `open == 1` 的按钮状态切换，或直接执行的手动买入 | 开启撤单、开启自动卖、开启卖出、开启自动买入、手动买入 |
| `warning` | 黄色/橙色 `bg-warning/10 text-warning` | `open == 0` 的按钮状态切换 | 关闭撤单、关闭自动卖、关闭卖出、关闭自动买入 |

判定代码（`MsgList/msg_list.py::_parse_command_to_msg`）：

```python
open_val = int(cmd.get('open', 1))
auto     = int(cmd.get('auto', 0))
strategy = int(cmd.get('strategy', 0))

if auto == 0 and strategy in (2, 3):
    msg_type = 'info'
elif open_val == 1:
    msg_type = 'success'
else:
    msg_type = 'warning'
```

说明：
- `auto=0` 表示该指令是立即执行的撤单或卖出操作，不属于按钮开关状态切换，因此标记为中性 `info`。
- `auto=1` 表示按钮状态切换，结合 `open` 字段区分“开启”（绿色）和“关闭”（黄色）。
- **手动买入特殊处理**：`strategy=1, type=1, auto=0` 的指令会聚合同一次点击的多账户指令，展示为 `手动买入{code}({name})，价格{price}，{账户}({vol}股)`，类型固定为 `success`。
- 前端 `getMsgClass()` 将 `type` 映射为 Tailwind 颜色类，渲染在 `#msg-content` 区域。

---

## 9. 相关文件索引

| 文件 | 说明 |
|---|---|
| `terminal/button_control.py` | 按钮状态维护与指令推送 |
| `terminal/command_push.py` | 撤单/手动卖/手动买入/定时定量买入指令构造 |
| `terminal/routes_command.py` | 交易终端指令路由（含策略配置 API） |
| `terminal/ord_msg_inline.py` | 撤单界面数据构造（Redis String key `List50:*` / `QxList:*` + MongoDB） |
| `terminal/routes_ord_msg_inline.py` | 撤单界面 API / SSE / 轻量轮询 / 主数据接口 / 全息盘口接口 / 撤单延迟监控路由 |
| `terminal/trade_hold.py` | 持仓数据读取与今昨仓判定 |
| `terminal/buy_ordin.py` | 买委托数据读取 |
| `terminal/sell_ordin.py` | 卖委托数据读取 |
| `terminal/usr_asset.py` | 账号资产数据读取 |
| `terminal/TaskinProgress.py` | 执行中任务读取（Redis 16380） |
| `terminal/user_task.py` | 买入任务管理后端核心（自动买入状态读取/切换） |
| `templates/terminal/right_top.html` | 右侧上半部分 Tab 容器（持仓/账号/买委托/卖委托） |
| `templates/terminal/trade_hold.html` | 昨持仓 / 今持仓表格模板 |
| `templates/terminal/cancel_order.html` | 撤单卡片初始渲染模板 |
| `templates/terminal/user_task.html` | 买入任务管理前端模板 |
| `MsgList/msg_list.py` | 消息列表反向解析与颜色标注 |
| `utils/client.py` | Redis/MongoDB 客户端初始化 |
| `utils/realtime_data.py` | 实时行情读取（SymbolDict 缓存层） |
| `utils/basedata.py` | Redis `stock_static:*` / `tick:*` key 构造与解析 |
| `utils/user_config.py` | 用户权限、策略配置持久化 |
| `app-beta.py` | 首页上下文构造与交易终端数据注入 |
| `templates/index.html` | 主监控页（内嵌交易终端） |
| `templates/terminal/trading_terminal.html` | 交易终端主 JS（含确认弹窗、自动买入轮询、自动卖参数缓存） |
| `templates/terminal/modify_config.html` | 用户配置 / 策略配置弹窗 |

---

## 10. 按钮权限资源

交易终端所有写入 Redis 的按钮操作均受权限控制。权限资源名与默认最大 permlev 如下（`permlev` 越小权限越大，`0=管理员`，`1=普通用户`，`2=访客`）：

| 权限资源 | 默认 max_permlev | 受控按钮/功能 | 当前状态 |
|---|---|---|---|
| `btn.manual_buy` | 0 | 定价买入确认/停止、自动买入管理、打板策略启动/停止、撤单界面策略参数修改 | 活跃使用 |
| `btn.auto_buy` | 0 | 打板策略启动/停止 | 历史资源，当前与 `btn.manual_buy` 合并使用 |
| `btn.priced_buy` | 0 | 定价买入确认按钮（前端 `.priced-buy-box-confirm` 映射为此资源） | 历史资源，后端实际校验 `btn.manual_buy` |
| `btn.manual_sell` | 0 | 手动卖按钮 | 活跃使用 |
| `btn.auto_sell` | 0 | 自动卖按钮、持仓一键开启/关闭卖出、单条开启/关闭卖出 | 活跃使用 |
| `btn.auto_cancel` | 0 | 撤单界面开启/关闭撤单、按股票撤全部、按单号撤单 | 活跃使用 |
| `btn.batch_cancel` | 0 | 批量撤单相关功能 | 当前未在前后端引用，为保留资源 |

- **权限初始化**：`utils/user_config.py::ensure_perm_rules_in_mongo()` 启动时同步默认规则到 MongoDB `Front_Info.PermissionRules`。
- **权限校验**：`terminal/routes_command.py::_check_btn_permission(resource)` 读取当前用户 `permlev`，与规则比较后决定是否放行。
- **前端权限映射**：`templates/terminal/trading_terminal.html` 中 `window._btnPermissionMap` 定义选择器到权限资源的映射，无权限时禁用按钮并提示“需要管理员权限”。

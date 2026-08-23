# qtmonitor 数据传输架构说明

> 更新日期：2026-08-17
> 本文档描述 qtmonitor（PyQt6 桌面交易监控端）的数据传输链路、端口分配与各链路的数据刷新周期。

---

## 1. 总体架构

采用 **"数据中枢 + 瘦客户端"** 架构：`server.py` 作为数据中枢统一连接所有数据库，通过 WSS 向一个或多个 `main.py`（PyQt 客户端）推送数据；客户端本身不直连数据库（降级模式除外）。

```
                       ┌──────────────── 外部数据源 ─────────────────┐
 MongoDB               新行情库（Redis）           老 Redis
 47.107.144.129:27017  10.0.0.5:6370 db=1         47.107.144.129:6370
 ├ UST_Cloud           ├ tick:{m}:{code}  最新价   db=1: 老行情 Stream（已空，弃用）
 │  ├ userorder   委托  ├ stock_static:*   名称/涨跌停
 │  ├ userposition 持仓 ├ code_type:*      股票类型  db=2: 指令 + 状态
 │  ├ userasset   资产  ├ List50:{m}:{code} 五十档  ├ ctrl:trade:switch  指令队列(LIST)
 │  └ accountinfo  账户  └ QxList:{m}:{code} 全息    ├ op:status:*       按钮状态
 └ Front_Info             （zlib+protobuf 单票 key）  └ SH/SZ{acc}StopBuy 自动买入开关
    CustomList  自定义账户                               （C++ 后端 brpop 消费指令）
                       │                                      ▲
                       │ 读                                    │ 写（指令下行）
                       ▼                                      │
              ┌─────────────────┐                            │
              │ server.py       │  DataHub 数据中枢            │
              │ wss://0.0.0.0:8765                           │
              └────────┬────────┘                            │
                       │ WSS 推送 init / tick / orders / refresh
                       ▼                                      │
              ┌─────────────────┐                            │
              │ main.py         │  PyQt6 客户端（UI）           │
              │ LeftPanel / RightPanel ── 按钮点击 ────────────┘
              └─────────────────┘
```

运行环境：应用跑在 Xvfb 虚拟显示 `:99` 上，通过 `x11vnc`（端口 5900，仅监听 localhost，需 SSH 隧道）远程查看。统一由 `start.sh` 启动/重启。

---

## 2. 端口与连接一览

| 端口 | 地址 | 协议/库 | 用途 | 谁连它 |
|---|---|---|---|---|
| 27017 | 47.107.144.129 | MongoDB（writer 账号） | 委托/持仓/资产/账户数据 | server.py（降级时 main.py） |
| 6370 db=1 | 10.0.0.5 | Redis（无 SSL 无密码） | 行情：tick / stock_static / code_type / List50 / QxList；持仓/资产/委托缓存：pos2:*、ast2:*、ord2:*（均优先于 Mongo）；打板策略状态：command_status:auto_buy:*、stg_task:*、stgconfig:1001:*；指令副本队列 usercommand（rpush，与 Web 终端共用） | server.py + main.py（打板策略、买入面板直连；ctrl.send 副本写入） |
| 6370 db=1 | 47.107.144.129 | Redis over SSL | 老行情 Stream（SZticksnap 等），已空，**已弃用** | — |
| 6370 db=2 | 47.107.144.129 | Redis over SSL | 指令队列 ctrl:trade:switch、按钮状态 op:status:*、自动买入开关 StopBuy | main.py（ctrl.send，只写）；C++ 后端消费 |
| 8765 | 0.0.0.0（客户端连 127.0.0.1） | WebSocket over TLS（自签名证书 ssl/ws/server.crt） | 服务端 → 客户端数据推送 | main.py 的 WSClient |
| 5900 | localhost | VNC（x11vnc） | 远程查看界面 | 用户（SSH 隧道） |

环境变量：`QTMONITOR_WS_URL`（默认 `wss://127.0.0.1:8765`）、`QTMONITOR_WS_SSL`（默认 true）、`MONGO_PASSWORD`（.env 加载）。

---

## 3. 上行链路（数据 → 界面）与传输周期

### 3.1 初始加载（连接建立时一次）

客户端启动 → WS 连接成功 → 服务端 `send_init()`：

1. `prime_stream_cache()`：从新行情库 `List50:*` / `QxList:*` 全量 scan+mget，回填五十档/全息内存缓存；
2. `load_all()`：Mongo 全量查账户 + 委托/持仓/资产（Redis `ord2:*`/`pos2:*`/`ast2:*` 优先，Mongo 兜底）+ 新行情库静态表/最新价；
3. 打包为 `init` 消息发送。

> 静态表（stocklist/账户名）在服务端有**日级缓存**（`_STATIC`，每天首次访问刷新）。

### 3.2 实时推送（服务端三个后台线程，广播给所有在线客户端）

| Worker | 周期 | 数据源 | 消息类型 | 驱动界面 | 端到端延迟估算 |
|---|---|---|---|---|---|
| `_stream_worker` | **0.5 秒** | 新行情库 `List50:*` / `QxList:*`（scan+mget 全量扫，按 datatime 去重只推变化） | `tick` | 撤单卡片五十档矩阵、全息弹窗 | 行情写入 Redis 后 **≤0.5s** 到屏 |
| `_cancel_worker` | **2 秒** | 委托（`ord2:*` 优先 + Mongo `userorder`，side=1 且 cancelable） | `orders` | 撤单卡片的用户挂单/剩手/卡片显隐 | 委托变化后 **≤2s** 到屏 |
| `_refresh_worker` | **5 秒** | 委托/持仓/资产（`ord2:*`/`pos2:*`/`ast2:*` 优先 + Mongo 兜底）+ `tick:*` 最新价 | `refresh` | 右侧买/卖委托列表、今/昨持仓、账号信息 | 数据变化后 **≤5s** 到屏 |

### 3.3 客户端分发

`WSClient` 按消息 `type` 分发回调：

- `LeftPanel` 监听 `tick` + `orders` → 更新撤单卡片；显示过滤条件：**新行情库存在该票 tick 数据** 且 **存在委托价 == 涨停价的可撤买单**（两个条件同时满足）。
- `RightPanel` 监听 `refresh` → diff 更新各表格。

### 3.4 界面内局部刷新周期

| 位置 | 周期 | 说明 |
|---|---|---|
| 全息弹窗 | 0.5 秒 | 弹窗内 QTimer 重绘卡片 `_qx_list` |
| 撤单卡片过期隐藏 | 2 秒检查一次，TTL 10 秒 | 无用户订单的卡片 10 秒后隐藏 |
| 买入面板（自动买入管理） | 5 秒 | 直读老 Redis db=2 的 StopBuy 开关 |
| 打板策略面板状态徽标 | 5 秒 | 直读新行情库 command_status:auto_buy:* |
| 消息列表 | 实时 | ctrl.send 监听器推送；启动时从 logs/ctrl.log 回填 |
| daily_reset | 每天 08:00 | 清空内存缓存与 Redis db=2 控制状态 |

### 3.5 降级模式（服务端不可用时）

WS 连接失败 → 客户端跳过服务端直连数据库：`load_all()` 本地初始化；`LeftPanel` 启动自己的 `_CancelWorker`（2 秒查 Mongo）+ `_StreamWorker`（0.5 秒轮询新行情库）。逻辑与服务端一致，只是数据不过 WSS。再失败则使用 `data/mock_data.py` 模拟数据。

---

## 4. 下行链路（界面 → 交易指令）

```
按钮点击 → data/ctrl.py send()
   ① LPUSH ctrl:trade:switch @ 47.107.144.129:6370 db=2   ← C++ 后端 brpop 实时消费
   ② RPUSH usercommand @ 10.0.0.5:6370 db=1（副本，与 Web 终端共用；失败仅告警）
   ③ 写 logs/ctrl.log 审计日志
   ④ 通知 UI 监听器 → 右侧"消息列表"实时显示
```

- **时效**：LPUSH 即时完成，后端 brpop 阻塞等待，指令延迟为毫秒级。
- **字段标准化**：`acc_id→account_id`、`sell_type/cancel_type→type`，自动注入 `send_time`（毫秒）。
- **配套状态写入**：
  - 按钮开关：`op:status:{1买|2卖|3撤}:{code}`（db=2，JSON 字典 `{账户: status}`，24h TTL）；
  - 自动买入开关：`SH/SZ{acc_id}StopBuy`（db=2，1/3=开 2=关）；
  - 打板策略：`command_status:auto_buy:{code}` / `stg_task:{task_id}` / `stgconfig:1001:taskid`（**新行情库 db=1**，与 Web 终端二期共用；指令仍走 ctrl:trade:switch）。

---

## 5. 数据格式备注

- **五十档（List50）/ 全息（QxList）**：新行情库单票 key，值为 **zlib 压缩 + protobuf** 编码；field 2=代码，field 3=时间戳，field 8=条数，field 9=packed varint 量能数组（List50 固定 50 条，QxList 上限 400 条）。解析代码：`data/live_data.py::_decode_vol_msg`。
- **tick:{m}:{code}**：JSON，含 `last_pr / total_trade_vol / total_bid_vol / total_ask_vol / datatime`。
- **stock_static:{m}:{code}**：JSON，含 `name / uplimit / downlimit`（注意字段名无下划线，非 up_limit）。
- **market 取值**：1=沪市，2=深市；代码前缀 6 → 沪市。

---

## 6. 关键文件索引

| 文件 | 职责 |
|---|---|
| `server.py` | WSS 服务端入口（8765，TLS） |
| `server/data_hub.py` | 数据中枢：三个推送 worker + init |
| `data/websocket_client.py` | 客户端 WS 封装（自动重连） |
| `data/live_data.py` | Mongo/新行情库读取、List50/QxList 解码、轮询与缓存 |
| `data/db_client.py` | Redis/Mongo 连接工厂（端口/库定义） |
| `data/ctrl.py` | 指令下发（ctrl:trade:switch + usercommand 双写）与状态读写（op:status:*） |
| `data/board_strategy.py` | 打板策略状态与指令（10.0.0.5 db=1 + ctrl 通道），含已报单清理与策略参数更新 |
| `data/priced_buy.py` | 定价买入状态与指令（手动买入/定时定量买入，10.0.0.5 db=1 + ctrl 通道） |
| `data/buy_task.py` | 自动买入开关（StopBuy 双格式，ctrl db=2 + 行情 db=1 双写） |
| `ui/left_panel.py` | 撤单界面（tick/orders 消费、显隐过滤） |
| `ui/right_panel.py` | 右侧持仓/委托/消息（refresh 消费、ctrl 监听） |
| `start.sh` | 一键重启（Xvfb/x11vnc/server/main） |

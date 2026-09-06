# qtmonitor 项目技术文档

> **文档版本：** v1.0  
> **生成日期：** 2026-06-22  
> **项目路径：** `/root/.openclaw/workspace/dyj/qtmonitor`

---

## 1. 项目概述

**qtmonitor** 是一款基于 **PyQt6** 构建的**股票/证券交易监控桌面应用程序**，采用 **C/S 架构**（客户端+服务端）设计。主要用于实时显示股票行情、管理持仓、处理委托订单（买入/卖出/撤单），服务于专业量化交易场景。

### 1.1 核心特性
- 实时股票行情监控（五十档量能矩阵）
- 持仓管理与盈亏实时计算
- 委托订单全流程管理（买/卖/撤）
- 多账户资产汇总展示
- 交易策略配置（定时定量、定时定比例卖出等）
- 支持 WebSocket 实时推送与本地直连双模式
- 每日自动初始化（早8点重置）
- 一键打包为 Windows 可执行文件

---

## 2. 系统架构

### 2.1 整体架构图

```
┌─────────────────────────────────────────────────────────────┐
│                      客户端 (PyQt6 GUI)                       │
│  ┌──────────────┐  ┌─────────────────────────────────────┐  │
│  │  LeftPanel   │  │           RightPanel                │  │
│  │  (撤单/买入) │  │  (持仓/资产/委托/卖出面板)          │  │
│  └──────────────┘  └─────────────────────────────────────┘  │
│  └────────────────────── MainWindow ──────────────────────┘  │
│                              │                              │
│                    WebSocket / Fallback                      │
│                              │                              │
└──────────────────────────────┼──────────────────────────────┘
                               │
                    ┌──────────┴──────────┐
                    ▼                     ▼
           ┌──────────────┐     ┌─────────────────┐
           │   服务端      │     │   本地直连模式   │
           │  (server.py)  │     │  Redis + MongoDB│
           │  WebSocket服务 │     │                 │
           └──────────────┘     └─────────────────┘
                    │
                    ▼
           ┌──────────────┐
           │   DataHub    │
           │  数据中枢     │
           └──────────────┘
                    │
         ┌──────────┼──────────┐
         ▼          ▼          ▼
    ┌─────────┐ ┌─────────┐ ┌─────────┐
    │Redis    │ │MongoDB  │ │WebSocket│
    │行情数据 │ │业务数据 │ │客户端   │
    └─────────┘ └─────────┘ └─────────┘
```

### 2.2 架构说明

| 组件 | 职责 | 说明 |
|------|------|------|
| **客户端** | GUI 展示 + 用户交互 | PyQt6 桌面应用，支持无边框窗口、暗色主题 |
| **服务端** | 数据聚合 + 广播推送 | WebSocket 服务器，聚合多数据源向客户端推送 |
| **DataHub** | 数据中枢 | 管理客户端连接、后台线程、数据转换 |
| **Redis** | 实时行情 + 指令队列 | Stream 结构存储 tick 数据，db=2 存储交易指令 |
| **MongoDB** | 业务数据持久化 | 账户、持仓、订单、资产等静态/准静态数据 |

---

## 3. 目录结构

```
qtmonitor/
├── main.py                  # 客户端入口：初始化 PyQt6 + 连接服务端
├── server.py                # 服务端入口：WebSocket + DataHub
├── settings.json            # 用户配置：交易策略、确认弹窗开关
├── BUILD_README.md          # Windows 打包说明 (PyInstaller)
├── build.bat                # Windows 打包批处理脚本
├── build.ps1                # Windows 打包 PowerShell 脚本
├── build_debug.bat          # 调试打包脚本
├── start.sh                 # Linux 启动脚本
├── patch.py                 # 补丁脚本
├── server.log               # 服务端运行日志
├── styles/
│   └── dark_theme.qss       # 暗色主题样式表（QSS）
├── ui/                      # 界面层
│   ├── main_window.py       # 主窗口：无边框 + 标题栏 + 左右分栏
│   ├── left_panel.py        # 左侧面板：撤单/买入界面 + 股票卡片
│   ├── right_panel.py       # 右侧面板：持仓/资产/委托 + 卖出面板
│   └── __init__.py
├── widgets/                 # 自定义组件
│   ├── stock_card.py        # 股票信息卡片（五十档量能矩阵）
│   ├── sell_panel.py        # 卖出操作面板
│   ├── order_matrix.py      # 订单矩阵显示组件
│   ├── state_badge.py       # 状态徽章组件（委托状态可视化）
│   ├── settings_dialog.py   # 设置弹窗（策略配置）
│   ├── hologram_dialog.py   # 全息/3D 效果弹窗
│   └── __init__.py
├── data/                    # 数据层
│   ├── websocket_client.py  # WebSocket 客户端封装（断线重连）
│   ├── live_data.py         # 数据加载/刷新逻辑（Redis+MongoDB）
│   ├── ctrl.py              # 指令发送模块（Redis lpush + 审计日志）
│   ├── db_client.py         # Redis/MongoDB 客户端工厂
│   ├── connection_pool.py   # 连接池管理
│   ├── mock_data.py         # 模拟数据（fallback 降级）
│   └── __init__.py
├── server/                  # 服务端层
│   ├── data_hub.py          # 数据中枢：广播 tick/orders/refresh
│   └── __init__.py
└── utils/                   # 工具层
    ├── resource_path.py     # 资源路径解析（兼容 PyInstaller 打包）
    └── __init__.py
```

---

## 4. 核心模块详解

### 4.1 客户端 GUI 层

#### 4.1.1 MainWindow (`ui/main_window.py`)

主窗口控制器，负责整体布局与生命周期管理。

| 属性/方法 | 说明 |
|-----------|------|
| `FramelessWindowHint` | 无边框窗口，支持自定义标题栏拖拽 |
| `QSplitter` | 左右分栏：LeftPanel (40%) + RightPanel (60%) |
| `_schedule_daily_reset()` | 每日早8点自动重置：清空 Redis 状态、刷新缓存、重新加载数据 |
| `closeEvent()` | 优雅退出：中断所有后台线程并等待3秒 |

**数据初始化流程：**
1. 优先连接 WebSocket 服务端获取 `init` 数据包
2. 服务端不可用时，fallback 直连本地 Redis + MongoDB (`live_data.load_all()`)
3. 数据库都失败时使用 `mock_data` 模拟数据

---

#### 4.1.2 LeftPanel (`ui/left_panel.py`)

左侧功能区，包含**撤单界面**和**买入界面**两个标签页。

**撤单界面核心机制：**

| 组件 | 说明 |
|------|------|
| `StockCard` | 股票信息卡片，动态创建/销毁 |
| `_StreamWorker` | 后台线程，每 **100ms** 从 Redis Stream 读取 tick 数据 |
| `_CancelWorker` | 后台线程，每 **2s** 查询 MongoDB 可撤订单 |
| `_expire_timer` | 每 2s 检查一次，无用户数据的卡片 10s 后自动隐藏 |

**数据流：**
```
Redis Stream (SZ/SH ticksnap) → StreamWorker → snap_update/new_code → StockCard.update_snap()
                                    ↓
MongoDB userorder → CancelWorker → refreshed → StockCard.update_cancelable_data()
```

**卡片状态管理：**
- `seen_codes`: 已创建卡片的代码集合，避免重复创建
- `expired_codes`: 已过期隐藏的代码，除非有新订单否则不再显示
- `no_user_since`: 记录卡片开始无用户数据的时间戳

---

#### 4.1.3 RightPanel (`ui/right_panel.py`)

右侧信息区，上下分栏布局。

**上半部分 - 标签页导航：**

| 标签页 | 内容 | 特殊功能 |
|--------|------|----------|
| **今持仓** | 当日交易持仓列表 | 显示盈亏（红涨绿跌） |
| **昨持仓** | 历史持仓列表 | 可启动/关闭自动卖出 |
| **账号信息** | 各账户总资产、可用资金 | 按账号名称排序 |
| **买委托列表** | 买入委托明细 | 可撤单操作，支持筛选 |

**下半部分 - 卖出区：**
- `SellPanel`: 卖出策略配置面板
- 卖委托列表：已卖出/待卖出订单明细

**交互功能：**
- 表头点击排序（今持仓/昨持仓支持按账号或股票名称排序）
- 复选框过滤（隐藏已卖出/已撤订单）
- 卖出按钮切换（启动/关闭卖出策略）
- 撤单确认弹窗（可配置关闭）

---

### 4.2 数据层

#### 4.2.1 数据库连接 (`data/db_client.py`)

| 连接函数 | 数据库 | 用途 | 关键参数 |
|----------|--------|------|----------|
| `make_redis()` | Redis db=1 | 行情数据 | host: `47.107.144.129:6370`, SSL 证书认证 |
| `make_redis_ctrl()` | Redis db=2 | 指令队列 + 状态 | 同上，db=2 |
| `make_mongo()` | MongoDB | 业务数据 | host: `47.107.144.129:27017`, 用户名: `writer` |

**SSL 证书配置：**
- `ssl/ca.crt` - CA 根证书
- `ssl/redis.crt` - 客户端证书
- `ssl/redis.key` - 客户端私钥

---

#### 4.2.2 数据加载 (`data/live_data.py`)

**核心函数：**

| 函数 | 调用时机 | 返回值 | 说明 |
|------|----------|--------|------|
| `load_all()` | 冷启动/初始化 | 8 元组 | 全量初始数据加载 |
| `refresh_orders()` | 每 5s 定时刷新 | 5 元组 | 增量刷新持仓/委托/资产 |
| `daily_reset_cache()` | 每日重置 | None | 清空内存缓存，强制重新加载 |

**`load_all()` 返回数据结构：**
```python
(
    USER_INFO,       # dict: 用户名, 总资产, 可用保证金, 总资产
    ORD_MSG_INLINE,  # dict: code -> 可撤单股票信息（含 fifty 档、用户标签、资金）
    TRADE_HOLD,      # list: 今日持仓明细
    PAST_HOLD,       # list: 历史持仓明细（含盈亏、可卖数量）
    USR_ASSET,       # list: 用户资产列表（账号、总资产、可用资金）
    BUY_ORDIN,       # list: 买入委托列表
    SELL_ORDIN,      # list: 卖出委托列表
    SELL_STOCK,      # dict: 当前卖出目标股票信息
)
```

**缓存策略：**
- `_STATIC` 字典：stocklist / accountinfo / CustomList 当日首次调用后缓存，盘中不变
- `_STREAM_CACHE`: 最近 tick 数据缓存，用于快速构建五十档矩阵
- `_TEST_CODES`: 过滤测试代码 `{"000001", "600000"}`

---

#### 4.2.3 指令控制 (`data/ctrl.py`)

交易指令发送与状态管理模块。

**指令发送流程：**
```
用户点击"撤单"/"卖出" → ctrl.send(payload) → Redis lpush 'ctrl:trade:switch' → C++ 后端 brpop 消费
```

**操作状态管理 (Redis db=2)：**
```
Key: op:status:{op_type}:{code}
Value: {account: status}  # status: 0=关闭, 1=开启

op_type: 1=买入, 2=卖出, 3=撤单
```

| 函数 | 用途 | 特性 |
|------|------|------|
| `send()` | 发送交易指令 | 写入 Redis 队列 + 审计日志，失败自动重连 |
| `set_status()` | 设置操作状态 | 使用 Redis Pipeline + Watch 实现乐观锁，重试3次 |
| `get_status()` | 查询操作状态 | 兼容新旧数据格式 |
| `clear_status()` | 清除操作状态 | 支持按账号粒度删除 |
| `daily_reset_redis()` | 每日重置 | 清空所有状态键 + 指令队列 |

**审计日志：**
- 路径：`logs/ctrl.log`
- 格式：`YYYY-MM-DD HH:MM:SS.ms | ip={local_ip} | {json_payload}`

---

#### 4.2.4 WebSocket 客户端 (`data/websocket_client.py`)

| 方法 | 说明 |
|------|------|
| `connect()` | 建立 WebSocket 连接，启动后台线程 |
| `wait_for_init()` | 阻塞等待服务端发送初始化数据（超时30s） |
| `on(msg_type, callback)` | 注册消息类型回调 |
| `send_cmd(payload)` | 发送指令到服务端 |
| `close()` | 关闭连接，停止重连 |

**自动重连机制：**
- 连接断开 → 等待 3s → 自动重新连接
- 支持 `init`, `tick`, `orders`, `refresh` 四种消息类型

---

### 4.3 服务端层

#### 4.3.1 DataHub (`server/data_hub.py`)

服务端数据中枢，管理 WebSocket 客户端连接与数据广播。

**三个后台线程：**

| 线程 | 数据源 | 间隔 | 广播内容 | 说明 |
|------|--------|------|----------|------|
| `_stream_worker` | Redis Stream | 实时 | `{"type": "tick", "code", "vols", "stream_type"}` | 行情快照/逐笔数据 |
| `_cancel_worker` | MongoDB | 2s | `{"type": "orders", "orders"}` | 可撤订单聚合 |
| `_refresh_worker` | Redis + MongoDB | 5s | `{"type": "refresh", "buy", "sell", "trade", "past", "asset"}` | 持仓/委托/资产刷新 |

**连接管理：**
- `clients`: WebSocket 客户端集合（线程安全）
- `broadcast()`: 异步广播，自动清理失效连接

---

## 5. 数据流详解

### 5.1 行情数据流

```
┌─────────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ 交易所/数据源   │────→│ Redis Stream │────→│ StreamWorker │────→│ WebSocket    │
│ (SZ/SH ticks)  │     │ (SZticksnap) │     │ (server)     │     │ broadcast    │
└─────────────────┘     └──────────────┘     └──────────────┘     └──────┬───────┘
                                                                         │
                                    ┌────────────────────────────────────┘
                                    ▼
                           ┌─────────────────┐
                           │  LeftPanel      │
                           │  _on_ws_tick()  │
                           │  StockCard      │
                           │  update_snap()  │
                           └─────────────────┘
```

### 5.2 订单数据流

```
┌─────────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ MongoDB         │────→│ CancelWorker │────→│ WebSocket    │────→│ LeftPanel    │
│ userorder       │     │ (server)     │     │ broadcast    │     │ _on_ws_orders│
│ (cancelable)    │     │ (聚合/计算)   │     │              │     │ StockCard     │
└─────────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
```

### 5.3 交易指令流

```
┌──────────────┐     ┌──────────────┐     ┌─────────────────┐     ┌──────────────┐
│ 用户点击     │────→│ ctrl.send()  │────→│ Redis db=2      │────→│ C++ 后端     │
│ "撤单"/"卖出" │     │ (client)     │     │ lpush ctrl:trade │     │ brpop 消费   │
└──────────────┘     └──────────────┘     └─────────────────┘     └──────────────┘
```

### 5.4 状态查询流

```
┌──────────────┐     ┌─────────────────────┐     ┌──────────────┐
│ UI 按钮状态  │←────│ ctrl.get_status()   │←────│ Redis db=2  │
│ 更新         │     │ op:status:{type}:{code}│     │ (Hash/Key)  │
└──────────────┘     └─────────────────────┘     └──────────────┘
```

---

## 6. 技术栈

| 层级 | 技术/库 | 版本要求 | 用途 |
|------|---------|----------|------|
| GUI 框架 | PyQt6 | - | 桌面应用界面、窗口管理、事件循环 |
| 网络通信 | websockets | - | 服务端 WebSocket 服务 |
| 网络通信 | websocket-client | - | 客户端 WebSocket 连接 |
| 缓存/消息 | Redis | - | 实时行情、指令队列、状态管理 |
| 数据库 | MongoDB | - | 业务数据持久化 |
| 驱动 | redis-py | - | Redis Python 客户端 |
| 驱动 | pymongo | - | MongoDB Python 客户端 |
| 打包 | PyInstaller | - | Windows 可执行文件打包 |
| 样式 | QSS | - | Qt StyleSheets 暗色主题 |
| 字体 | 文泉驿/微软雅黑 | - | 中文显示优化 |

---

## 7. 配置文件

### 7.1 settings.json

```json
{
  "confirm_sell": true,           // 卖出前是否弹窗确认
  "confirm_cancel": true,         // 撤单前是否弹窗确认
  "strategies": [                 // 卖出策略列表
    {
      "type": "定时定量",
      "param1": 2000,             // 参数1：数量/时间间隔
      "param2": 3000              // 参数2：价格/比例
    },
    {
      "type": "定时定比例卖出",
      "param1": 100,
      "param2": 3000
    },
    {
      "type": "低买一量",
      "param1": 2000,
      "param2": 3000
    }
  ],
  "default_strategy_idx": 1       // 默认策略索引（从1开始）
}
```

---

## 8. 部署与运行

### 8.1 环境要求

- **操作系统：** Windows 10/11（主要），Linux（辅助）
- **Python：** 3.10 或更高版本
- **网络：** 可访问 Redis 服务器 `47.107.144.129:6370` 和 MongoDB `47.107.144.129:27017`

### 8.2 依赖安装

```bash
pip install PyQt6 pymongo redis pandas numpy akshare curl_cffi cryptography websockets websocket-client
```

### 8.3 开发环境运行

```bash
# 客户端
cd qtmonitor
python main.py

# 服务端（可选，如不使用本地直连模式）
python server.py
```

### 8.4 Windows 打包

```bash
# 方法1：双击运行 build.bat
# 方法2：PowerShell
.\build.ps1
# 方法3：手动
pyinstaller qtmonitor.spec --clean
```

**打包输出：**
- 单文件模式：`dist/qtmonitor/qtmonitor.exe`（启动稍慢，方便分发）
- 单目录模式：`dist/qtmonitor/` 文件夹（启动更快，适合本地使用）

**打包包含资源：**
| 路径 | 说明 |
|------|------|
| `styles/` | QSS 样式表 |
| `ssl/` | Redis SSL 证书 |
| `settings.json` | 默认配置 |
| `data/`, `ui/`, `widgets/`, `utils/` | Python 源码模块 |

---

## 9. 关键设计决策

### 9.1 双模式运行（WebSocket / 本地直连）

| 模式 | 适用场景 | 优点 | 缺点 |
|------|----------|------|------|
| **WebSocket** | 生产环境、多客户端 | 服务端统一管理，客户端轻量 | 依赖服务端可用性 |
| **本地直连** | 开发调试、单机运行 | 不依赖服务端，直接查数据库 | 客户端重，连接管理复杂 |

### 9.2 数据缓存策略

| 缓存类型 | 数据 | 失效条件 | 说明 |
|----------|------|----------|------|
| 日级缓存 | stocklist, accountinfo, CustomList | 跨日重置 | 盘中不变，减少查询 |
| Stream 缓存 | 最近 tick 数据 | 内存持久 | 冷启动时回溯填充 |
| 状态缓存 | 操作状态 (Redis db=2) | 24h TTL | 跨日自动清理 |

### 9.3 容错机制

| 场景 | 处理策略 |
|------|----------|
| WebSocket 断开 | 自动重连（3s 间隔） |
| Redis 断开 | 后台线程自动重建连接 |
| MongoDB 断开 | 后台线程自动重建连接 |
| 服务端不可用 | Fallback 本地直连 |
| 数据库都不可用 | 使用 mock_data 模拟数据 |

---

## 10. 安全注意事项

> ⚠️ **以下信息已做安全处理，实际部署时请加强防护**

| 项目 | 说明 | 建议 |
|------|------|------|
| MongoDB 密码 | 当前硬编码于 `db_client.py` | 使用环境变量或密钥管理服务 |
| Redis 密码 | 依赖 SSL 证书认证 | 定期轮换证书 |
| WebSocket 地址 | 硬编码 `ws://111.9.14.34:8765` | 支持配置化 |
| 指令队列 | 无额外鉴权 | 增加消息签名验证 |

---

## 11. 扩展建议

| 方向 | 建议 |
|------|------|
| 买入界面 | 当前仅占位，需实现买入委托表单 |
| 行情图表 | 增加 K 线图、分时图 |
| 告警系统 | 价格异动、持仓盈亏阈值告警 |
| 多屏支持 | 窗口拖拽分屏、独立组件 |
| 日志中心 | 统一日志收集与分析 |
| 配置中心 | 服务端下发配置，支持动态更新 |

---

*文档结束*

cd /home/mgadmin/qtmonitor
./start.sh



Qt程序 → Xvfb内存渲染 → x11vnc抓屏(每5ms轮询+Damage检测) 
→ tight编码 → SSH隧道加密 → 网络 → TigerVNC解码显示


Xvfb（X Virtual Framebuffer）— 虚拟显示器
一台没有显示器的 Linux 服务器上，Qt 这类图形程序必须连接一个 X 显示服务才能运行，否则启动就报错。
Xvfb 就是一个纯软件的"假显示器"
x11vnc — 屏幕直播员
VNC 是远程桌面协议。x11vnc 的作用是：把 Xvfb 那块内存里的画面抓取下来，编码后通过网络发给远程的人，同时把远程的鼠标键盘操作转发回去。



Windows：.exe
macOS：.app或 .dmg
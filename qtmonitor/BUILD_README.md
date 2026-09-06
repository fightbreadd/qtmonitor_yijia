# qtmonitor 打包与分发说明

## 分发版的安全设计（别人只能用，不能改代码）

打包时已做以下处理：

| 措施 | 说明 |
|------|------|
| 不打包含源码 | `data/`、`ui/`、`widgets/`、`utils/` 的 `.py` 源码**不会**出现在发布包里，只以编译后的字节码嵌入 exe 内部 |
| 不打包含密钥 | `.env`（MongoDB 密码）、`ssl/redis.key`（Redis 私钥）、`ssl/ca.crt` 一律不打包 |
| 无控制台窗口 | 分发版不弹出黑色控制台窗口（排错时可在 spec 中改回 `console=True`） |
| 仅前端资源 | 只带样式表、WS 服务端公钥证书（`ssl/ws/server.crt`）、默认配置 `settings.json` |

> 注意：分发出去的前端**必须连接你的 WS 服务端**（`wss://服务器IP:8765`）才有数据。
> 因为数据库密码和 Redis 私钥没有打包，用户无法直连数据库（这也是故意的）。
> 指定服务端地址：在用户机器上设置环境变量 `QTMONITOR_WS_URL=wss://你的服务器:8765`。
>
> 另需说明：PyInstaller 打包的字节码理论上可被专业工具提取反编译，能挡住普通用户，
> 但挡不住专业逆向。如需更强保护，可后续用 Cython 把核心模块编译为二进制。

## GitHub Actions 云打包（Mac / Windows）

仓库已配置 `.github/workflows/build.yml`，无需自己拥有 Mac：

1. 把项目推送到 GitHub 仓库
2. 仓库页面 → **Actions** → **Build Installers** → **Run workflow**
3. 等待构建完成，在 Artifacts 中下载：
   - `qtmonitor-mac.zip` — Mac 版（解压得到 `qtmonitor.app`）
   - `qtmonitor-windows.zip` — Windows 版（解压得到 `qtmonitor/` 目录）
4. 打 tag（如 `git tag v1.0.0 && git push origin v1.0.0`）也会自动触发构建

### Mac 用户首次运行

由于 .app 未做 Apple 开发者签名，首次打开会被 Gatekeeper 拦截，二选一：

- 右键点击 `qtmonitor.app` → **打开** → 在弹窗中再点 **打开**
- 或终端执行：`xattr -dr com.apple.quarantine /path/to/qtmonitor.app`

### 关于源码可见性的提醒

GitHub Actions 打包只需要仓库里有代码，**用户拿到的是构建产物 zip，不含源码**。
如果仓库设为 Private，用户连源码都接触不到。

### 必须提交到仓库的文件

云打包从仓库拉代码，以下文件必须 commit/push 上去：

- `qtmonitor.spec`（已在 .gitignore 中加了例外 `!qtmonitor.spec`）
- `.github/workflows/build.yml`
- `certs/ws/server.crt`（WS 服务端公钥证书。本机的 `ssl/` 是指向 `/home/mgadmin/ssl` 的软链接，Git 无法跟踪，所以打包改用仓库内的真实副本 `certs/ws/server.crt`）
- 其余源码、styles、settings.json、requirements.txt 等

`.env` 和 `ssl/redis.key` 等密钥已被 .gitignore 排除，**不要**提交。

## 本地手动打包（Windows）

## 环境要求

- Windows 10 / Windows 11
- Python 3.10 或更高版本
- 建议安装 [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)（某些依赖需要编译）

## 打包步骤

### 方法一：双击运行（最简单）

1. 将项目文件夹复制到 Windows 电脑
2. 双击运行 `build.bat`
3. 等待打包完成
4. 在 `dist\qtmonitor\` 目录下找到 `qtmonitor.exe`

### 方法二：PowerShell（推荐）

```powershell
# 进入项目目录
cd qtmonitor

# 执行打包脚本
.\build.ps1
```

### 方法三：命令行手动打包

```powershell
# 1. 安装 PyInstaller
pip install pyinstaller

# 2. 安装项目依赖（如有 requirements.txt）
pip install -r requirements.txt

# 3. 执行打包
pyinstaller qtmonitor.spec --clean

# 4. 打包完成后，exe 位于 dist\qtmonitor\qtmonitor.exe
```

## 打包配置说明

### 单文件模式 vs 单目录模式

当前 `qtmonitor.spec` 默认使用**单文件模式**（只有一个 `qtmonitor.exe`）：
- 优点：只有一个文件，方便分发
- 缺点：启动时稍慢（需要解压到临时目录）

如需切换到**单目录模式**（一个文件夹，内含 exe 和依赖）：
1. 打开 `qtmonitor.spec`
2. 注释掉"方案二"（单文件）的 `EXE` 块
3. 取消注释"方案一"（单目录）的 `EXE` 块
4. 重新运行打包命令

### 包含的资源文件

打包时自动包含以下文件/目录：

| 路径 | 说明 |
|------|------|
| `styles/` | 界面样式表（dark_theme.qss） |
| `ssl/` | Redis SSL 证书（ca.crt, redis.crt, redis.key） |
| `settings.json` | 默认配置文件 |
| `data/`, `ui/`, `widgets/`, `utils/` | Python 源码模块 |

### 用户数据目录

打包后的 exe 运行时：
- **配置文件** (`settings.json`) 和 **日志** (`logs/`) 会存放在 **exe 所在目录**
- 这样用户可以自由修改配置，且不会在系统临时目录中丢失数据

## 常见问题

### Q: 打包后运行报错 "找不到 PyQt6"？
A: 确保在 Windows 上先执行 `pip install PyQt6 pymongo redis pandas numpy akshare curl_cffi cryptography`

### Q: 打包后 SSL 连接失败？
A: `ssl/` 目录下的证书文件已打包进 exe 内部。如果手动移动 exe，确保证书已正确嵌入。如使用单目录模式，证书会作为独立文件存在于 `dist/qtmonitor/ssl/` 中。

### Q: 如何减小 exe 体积？
A: 在 `qtmonitor.spec` 的 `excludes` 列表中继续添加不需要的包。当前已排除 `matplotlib`, `tkinter`, `unittest` 等。

### Q: 杀毒软件报毒？
A: PyInstaller 打包的 exe 有时会被误报。可尝试：
- 使用 `--onefile` 换成 `--onedir` 模式
- 对 exe 进行代码签名
- 将输出目录加入杀毒软件白名单



## VNC 远程查看界面

```bash
# 本机建立 SSH 隧道
ssh -L 5900:localhost:5900 mg_ubt24

# 然后用 VNC 客户端连接 localhost:5900
```


# 1. 进入目录
cd /home/mgadmin/qtmonitor

# 2. 关闭旧进程
pkill -f "python.*main.py"

# 3. 确认已关闭
ps aux | grep "main.py" | grep -v grep

# 4. 重新启动（后台运行，日志输出到 /tmp/qtmonitor.log）
DISPLAY=:99 ./venv/bin/python main.py &> /tmp/qtmonitor.log &



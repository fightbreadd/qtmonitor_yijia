# qtmonitor 常用命令手册

## 服务器信息

| 别名 | 地址 | 说明 |
|------|------|------|
| mg_ubt24 | 10.0.0.31 (经跳板机) | qtmonitor 运行机器 |

---

## qtmonitor 进程管理

```bash
# 启动 / 重启
ssh mg_ubt24 "cd ~/qtmonitor && bash start.sh"

# 检查是否在运行（含 CPU/内存）
ssh mg_ubt24 "ps aux | grep 'python.*main.py' | grep -v grep"

# 强制杀掉旧进程
ssh mg_ubt24 "pkill -f 'python.*main.py'"
```

## 日志查看

```bash
# 查看最近 50 条控制指令日志
ssh mg_ubt24 "tail -50 ~/qtmonitor/logs/ctrl.log"

# 实时跟踪日志
ssh mg_ubt24 "tail -f ~/qtmonitor/logs/ctrl.log"

# 查看启动日志
ssh mg_ubt24 "cat /tmp/qtmonitor.log"
```

## 文件操作

```bash
# 查看项目结构
ssh mg_ubt24 "ls -la ~/qtmonitor/"

# 查看 settings.json
ssh mg_ubt24 "cat ~/qtmonitor/settings.json"

# 修改 settings.json 后重启生效
ssh mg_ubt24 "cd ~/qtmonitor && bash start.sh"
```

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
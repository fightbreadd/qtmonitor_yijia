#!/bin/bash
# 启动 qtmonitor（依赖已有的 Xvfb :99）

DISPLAY_NUM=":99"
LOG="/tmp/qtmonitor.log"
VNC_LOG="/tmp/x11vnc.log"
APP_DIR="$(cd "$(dirname "$0")" && pwd)"

# 确认 Xvfb 在跑
if ! pgrep -f "Xvfb $DISPLAY_NUM" > /dev/null; then
    echo "[启动] Xvfb $DISPLAY_NUM ..."
    Xvfb $DISPLAY_NUM -screen 0 1920x1080x24 &
    sleep 1
fi

# 关掉旧的应用进程
if pgrep -f "python.*main.py" > /dev/null; then
    echo "[重启] 关闭旧进程..."
    pkill -f "python.*main.py"
    sleep 1
fi

# 启动 x11vnc（如未运行）
if ! pgrep x11vnc > /dev/null; then
    echo "[启动] x11vnc 端口 5900..."
    x11vnc -display $DISPLAY_NUM -nopw -listen localhost -forever -bg -o "$VNC_LOG"
fi

# 启动应用
echo "[启动] qtmonitor..."
DISPLAY=$DISPLAY_NUM "$APP_DIR/venv/bin/python" "$APP_DIR/main.py" &> "$LOG" &
sleep 2

if pgrep -f "python.*main.py" > /dev/null; then
    echo "[OK] 应用已启动，PID=$(pgrep -f 'python.*main.py')"
    echo "[VNC] 在本机执行: ssh -L 5900:localhost:5900 mg_ubt24"
    echo "      然后 VNC 客户端连接 localhost:5900"
else
    echo "[错误] 启动失败，查看日志: cat $LOG"
    cat "$LOG"
fi

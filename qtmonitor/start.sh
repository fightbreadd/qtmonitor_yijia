#!/bin/bash
# 启动 qtmonitor（依赖已有的 Xvfb :99）

DISPLAY_NUM=":99"
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$APP_DIR/venv/bin/python3"

# 加载本地环境变量（如 MONGO_PASSWORD）
if [ -f "$APP_DIR/.env" ]; then
    set -a
    # shellcheck source=/dev/null
    . "$APP_DIR/.env"
    set +a
fi
APP_LOG="/tmp/qtmonitor.log"
SERVER_LOG="/tmp/qtmonitor_server.log"
VNC_LOG="/tmp/x11vnc.log"

# 确认 Xvfb 在跑；若未运行则用更稳定的参数启动
if ! pgrep -f "Xvfb $DISPLAY_NUM" > /dev/null; then
    echo "[启动] Xvfb $DISPLAY_NUM ..."
    Xvfb $DISPLAY_NUM -ac -noreset +extension GLX +extension RANDR +extension DAMAGE +extension XFIXES -screen 0 1920x1080x24 &
    sleep 1
fi

# 关掉旧的应用进程和服务端进程
echo "[重启] 关闭旧进程..."
pkill -f "python.*main.py" 2>/dev/null || true
pkill -f "python.*server.py" 2>/dev/null || true
# 同时重启 x11vnc，确保新的共享参数生效
pkill -9 x11vnc 2>/dev/null || true
sleep 2

# 释放 8765 端口（防止 TIME_WAIT 或残留）
for pid in $(lsof -t -i:8765 2>/dev/null); do
    kill -9 "$pid" 2>/dev/null || true
done
sleep 1

# 启动 WebSocket 服务端
echo "[启动] WebSocket server..."
PYTHONUNBUFFERED=1 DISPLAY=$DISPLAY_NUM "$PYTHON" -u "$APP_DIR/server.py" > "$SERVER_LOG" 2>&1 &
SERVER_PID=$!

# 等待服务端端口就绪（最多 10 秒）
for i in {1..20}; do
    if ss -tln 2>/dev/null | grep -q ":8765"; then
        echo "[OK] WebSocket server 已就绪 (pid=$SERVER_PID)"
        break
    fi
    if ! kill -0 $SERVER_PID 2>/dev/null; then
        echo "[错误] WebSocket server 启动失败，查看日志: $SERVER_LOG"
        cat "$SERVER_LOG"
        exit 1
    fi
    sleep 0.5
done

# 启动 x11vnc
# -shared:  允许多个 VNC 客户端同时连接，避免旧连接残留导致新连接被拒绝
# -forever: 持续监听新连接
# -localhost + -noipv6: 仅绑定 127.0.0.1，强制走 SSH 隧道访问（此前 -listen localhost 会同时暴露 [::]:5900 IPv6 端口）
# 启用 DAMAGE 区域更新（去掉 -noxdamage）：只传变化区域，点击响应明显更快；Xvfb 支持该扩展
# -wait 5 -deferupdate 1: 降低抓屏轮询间隔，减少点击后的画面延迟
# -noxfixes: 在 Xvfb 上更稳定，避免部分客户端闪退
# -cursor arrow: 固定光标，减少光标扩展带来的兼容性问题
echo "[启动] x11vnc 端口 5900..."
x11vnc -display $DISPLAY_NUM -nopw -localhost -noipv6 -forever -shared -bg \
       -wait 5 -deferupdate 1 -noxfixes -cursor arrow -o "$VNC_LOG"

# 清理可能卡住的键盘状态（如 x11vnc 日志里曾出现 key_down=50 Shift_L）
if command -v xset >/dev/null 2>&1; then
    DISPLAY=$DISPLAY_NUM xset r on 2>/dev/null || true
fi

# 启动应用
echo "[启动] qtmonitor..."
PYTHONUNBUFFERED=1 DISPLAY=$DISPLAY_NUM "$PYTHON" -u "$APP_DIR/main.py" > "$APP_LOG" 2>&1 &
APP_PID=$!
sleep 2

if kill -0 $APP_PID 2>/dev/null; then
    echo "[OK] 应用已启动，PID=$APP_PID"
    echo "[VNC] 在本机执行: ssh -L 5900:localhost:5900 mg_ubt24"
    echo "      然后 VNC 客户端连接 localhost:5900"
else
    echo "[错误] 应用启动失败，查看日志: $APP_LOG"
    cat "$APP_LOG"
    exit 1
fi

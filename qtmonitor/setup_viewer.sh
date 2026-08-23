#!/bin/bash
# 为 VNC 观看者创建一个"只能转发端口、不能登录 shell"的 SSH 账号。
# 用法:
#   sudo bash setup_viewer.sh <用户名>           # 交互设置密码
#   sudo bash setup_viewer.sh <用户名> <公钥文件> # 免密（推荐，传入对方 .pub 公钥）
#
# 观看者之后只需要：
#   ssh -N -L 5900:127.0.0.1:5900 <用户名>@<本机IP>
#   然后用 TigerVNC 连接 127.0.0.1:5900

set -e

USER_NAME="${1:?用法: sudo bash setup_viewer.sh <用户名> [公钥文件]}"
PUBKEY_FILE="$2"

if id "$USER_NAME" &>/dev/null; then
    echo "[跳过] 用户 $USER_NAME 已存在"
else
    # nologin shell：只允许 SSH 端口转发，登录 shell 会被拒绝（ssh -N 不受影响）
    useradd -m -s /usr/sbin/nologin "$USER_NAME"
    echo "[OK] 已创建用户 $USER_NAME（nologin shell，仅端口转发）"
fi

if [ -n "$PUBKEY_FILE" ]; then
    # 密钥登录 + 限制：只允许转发到本机 5900，禁用 pty/agent/X11 转发
    HOME_DIR=$(eval echo "~$USER_NAME")
    mkdir -p "$HOME_DIR/.ssh"
    {
        printf 'restrict,permitopen="127.0.0.1:5900" '
        cat "$PUBKEY_FILE"
    } >> "$HOME_DIR/.ssh/authorized_keys"
    chown -R "$USER_NAME:$USER_NAME" "$HOME_DIR/.ssh"
    chmod 700 "$HOME_DIR/.ssh"
    chmod 600 "$HOME_DIR/.ssh/authorized_keys"
    echo "[OK] 已安装公钥（restrict + 仅允许转发 127.0.0.1:5900）"
else
    echo "请设置 $USER_NAME 的登录密码（观看者 ssh 时输入）:"
    passwd "$USER_NAME"
fi

echo
echo "完成。观看者使用方式："
echo "  ssh -N -L 5900:127.0.0.1:5900 $USER_NAME@<本机IP>"
echo "  TigerVNC 连接: 127.0.0.1:5900"

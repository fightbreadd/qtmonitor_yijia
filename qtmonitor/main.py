import sys
import os
import time

# 强制 stdout 行缓冲，确保重定向到文件时日志实时可见
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

from utils.resource_path import resource_path, app_dir

sys.path.insert(0, os.path.dirname(__file__))

from PyQt6.QtWidgets import QApplication, QDialog
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtCore import QObject, pyqtSignal
from ui.main_window import MainWindow
from ui.login_dialog import LoginDialog


def load_stylesheet(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        print(f"[warn] stylesheet not found: {path}")
        return ""


def _token_path() -> str:
    return os.path.join(app_dir(), '.qtmonitor_token')


def _load_token():
    try:
        with open(_token_path(), 'r', encoding='utf-8') as f:
            return f.read().strip() or None
    except OSError:
        return None


def _save_token(token: str):
    fd = os.open(_token_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(token)


def _ensure_connected(ws, timeout=8) -> bool:
    """等待 WS 连接就绪（认证失败后客户端不重连，需要重新 connect）。"""
    if ws.connected:
        return True
    ws._should_reconnect = True
    ws.connect()
    t0 = time.time()
    while not ws.connected and time.time() - t0 < timeout:
        time.sleep(0.1)
    return ws.connected


def _login_dialog_loop(ws, parent=None, err=None) -> bool:
    """弹登录窗循环尝试登录，成功返回 True（并保存 token），取消返回 False。"""
    ws.token = None  # 清掉过期 token，避免重连时 on_open 又自动发旧 token
    # 短信验证码登录默认关闭；阿里云短信申请好后设 QTMONITOR_SMS_LOGIN=true 启用
    sms_enabled = os.environ.get(
        'QTMONITOR_SMS_LOGIN', 'false').lower() in ('1', 'true', 'yes')
    while True:
        dlg = LoginDialog(error=err, parent=parent,
                          ws=ws if sms_enabled else None,
                          ensure_connected=lambda: _ensure_connected(ws))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        mode, account, secret = dlg.credentials()
        if not _ensure_connected(ws):
            err = "无法连接服务端"
            continue
        if mode == 'sms':
            ws.login_by_code(account, secret)
        else:
            ws.login(account, secret)
        ok, err = ws.wait_for_auth(timeout=12)
        if ok:
            _save_token(ws.token)
            return True
        err = err or "认证超时"


def _connect_and_auth(ws):
    """连接服务端并完成 JWT 认证（token 快速通道 + 登录弹窗）。

    认证成功返回 True；用户取消或连接失败返回 False。
    """
    ws.token = _load_token()
    ws.connect()
    if ws.token:
        ok, _ = ws.wait_for_auth(timeout=12)
        if ok:
            return True
    # token 不存在/已过期 → 登录弹窗
    return _login_dialog_loop(ws)


class _ReloginBridge(QObject):
    """把 WS 后台线程的 auth_fail 事件安全地转发到 UI 线程。"""
    required = pyqtSignal(str)


def _register_relogin(ws, win):
    """运行中 token 过期/失效（重连认证被拒）时，自动弹重新登录窗口。"""
    bridge = _ReloginBridge(parent=win)
    state = {'showing': False}

    def _show(reason):
        if state['showing']:
            return  # 防止重试过程中的 auth_fail 反复弹窗
        state['showing'] = True
        try:
            if _login_dialog_loop(ws, parent=win, err=f'登录已失效：{reason}'):
                print('[OK] 重新登录成功，数据推送已恢复')
            else:
                print('[warn] 用户取消重新登录，数据推送将停止，重启程序可再次登录')
        finally:
            state['showing'] = False

    bridge.required.connect(_show)
    ws.on('auth_fail', lambda msg: bridge.required.emit(
        (msg or {}).get('reason', 'token 无效或已过期')))


def main():
    app = QApplication(sys.argv)

    # 优先使用文泉驿字体（Linux），回退到微软雅黑（Windows）
    preferred = ["WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
                 "Noto Sans CJK SC", "Microsoft YaHei", "SimHei"]
    available = QFontDatabase.families()
    font_name = next((f for f in preferred if f in available), "sans-serif")
    app.setFont(QFont(font_name, 12))

    qss_path = resource_path("styles/dark_theme.qss")
    app.setStyleSheet(load_stylesheet(qss_path))

    # ── 连接服务端，登录认证（JWT）后获取初始数据 ─────────────
    ws = None
    init_data = None
    try:
        from data.websocket_client import WSClient
        ws_url = os.environ.get("QTMONITOR_WS_URL", "wss://127.0.0.1:8765")
        ws = WSClient(ws_url)
        if _connect_and_auth(ws):
            init_data = ws.wait_for_init(timeout=10)
            if init_data:
                print("[OK] 已连接服务端")
        else:
            ws.close()
            sys.exit(0)
    except SystemExit:
        raise
    except Exception as e:
        print(f"[warn] 服务端连接失败: {e}")

    if init_data:
        USER_INFO = init_data["user_info"]
        ORD_MSG_INLINE = init_data["ord_msg_inline"]
        TRADE_HOLD = init_data["trade_hold"]
        PAST_HOLD = init_data["past_hold"]
        USR_ASSET = init_data["usr_asset"]
        BUY_ORDIN = init_data["buy_ordin"]
        SELL_ORDIN = init_data["sell_ordin"]
        SELL_STOCK = init_data["sell_stock"]
    else:
        # fallback：本地直连数据库
        try:
            from data.live_data import load_all
            (USER_INFO, ORD_MSG_INLINE, TRADE_HOLD, PAST_HOLD,
             USR_ASSET, BUY_ORDIN, SELL_ORDIN, SELL_STOCK) = load_all()
            print("[OK] 使用本地数据库")
        except Exception as e:
            print(f"[warn] 数据库加载失败，使用模拟数据: {e}")
            from data.mock_data import (ORD_MSG_INLINE, TRADE_HOLD, PAST_HOLD,
                                        USR_ASSET, BUY_ORDIN, SELL_ORDIN,
                                        SELL_STOCK, USER_INFO)

    win = MainWindow(
        user_info      = USER_INFO,
        ord_msg_inline = ORD_MSG_INLINE,
        trade_hold     = TRADE_HOLD,
        past_hold      = PAST_HOLD,
        usr_asset      = USR_ASSET,
        buy_ordin      = BUY_ORDIN,
        sell_ordin     = SELL_ORDIN,
        sell_stock     = SELL_STOCK,
        ws_client      = ws if init_data else None,
    )
    # 运行中 token 过期/失效时自动弹重新登录（仅 WS 模式下）
    if ws and init_data:
        _register_relogin(ws, win)
    # 以窗口模式启动（1380x860，见 MainWindow.__init__），小屏幕也能看全；
    # 标题栏的放大按钮仍可随时最大化
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

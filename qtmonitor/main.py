import sys
import os

# 强制 stdout 行缓冲，确保重定向到文件时日志实时可见
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

from utils.resource_path import resource_path

sys.path.insert(0, os.path.dirname(__file__))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFont, QFontDatabase
from ui.main_window import MainWindow


def load_stylesheet(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        print(f"[warn] stylesheet not found: {path}")
        return ""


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

    # ── 连接服务端获取初始数据 ────────────────────────────
    ws = None
    init_data = None
    try:
        from data.websocket_client import WSClient
        ws_url = os.environ.get("QTMONITOR_WS_URL", "wss://127.0.0.1:8765")
        ws = WSClient(ws_url)
        ws.connect()
        init_data = ws.wait_for_init(timeout=10)
        if init_data:
            print("[OK] 已连接服务端")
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
    # 以窗口模式启动（1380x860，见 MainWindow.__init__），小屏幕也能看全；
    # 标题栏的放大按钮仍可随时最大化
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

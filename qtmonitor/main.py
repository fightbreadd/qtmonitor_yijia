import sys
import os

from utils.resource_path import resource_path

sys.path.insert(0, os.path.dirname(__file__))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFont, QFontDatabase
from ui.main_window import MainWindow

try:
    from data.live_data import load_all
    (USER_INFO, ORD_MSG_INLINE, TRADE_HOLD, PAST_HOLD,
     USR_ASSET, BUY_ORDIN, SELL_ORDIN, SELL_STOCK) = load_all()
    print("[OK] 已连接真实数据库")
except Exception as e:
    print(f"[warn] 数据库加载失败，使用模拟数据: {e}")
    from data.mock_data import (ORD_MSG_INLINE, TRADE_HOLD, PAST_HOLD,
                                USR_ASSET, BUY_ORDIN, SELL_ORDIN,
                                SELL_STOCK, USER_INFO)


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

    win = MainWindow(
        user_info      = USER_INFO,
        ord_msg_inline = ORD_MSG_INLINE,
        trade_hold     = TRADE_HOLD,
        past_hold      = PAST_HOLD,
        usr_asset      = USR_ASSET,
        buy_ordin      = BUY_ORDIN,
        sell_ordin     = SELL_ORDIN,
        sell_stock     = SELL_STOCK,
    )
    win.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

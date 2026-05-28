from PyQt6.QtWidgets import QLabel
from PyQt6.QtCore import Qt

STATE_BG = {
    "全部成交": "#2e7d32",
    "已报":     "#1565c0",
    "部分成交": "#e65100",
    "已撤单":   "#546e7a",
    "拒绝":     "#b71c1c",
    "部成部撤": "#bf360c",
}


class StateBadge(QLabel):
    def __init__(self, state: str, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(72)
        self.setState(state)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def setState(self, state: str):  # 委托状态表格刷新时调用，更新文字和背景色
        self.setText(state)
        bg = STATE_BG.get(state, "#546e7a")
        self.setStyleSheet(
            f"background-color:{bg}; color:white; border-radius:3px;"
            f"padding:1px 4px; font-size:11px;"
        )

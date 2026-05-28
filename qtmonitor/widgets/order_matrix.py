from PyQt6.QtWidgets import QTableWidget, QTableWidgetItem, QAbstractItemView, QStyledItemDelegate, QStyleOptionViewItem
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QBrush

_HIGHLIGHT_ROLE = Qt.ItemDataRole.UserRole + 1


class _HighlightDelegate(QStyledItemDelegate):
    """QSS 会覆盖 setBackground()，用 delegate 直接 paint 背景色。"""

    def paint(self, painter, option, index):
        color_str = index.data(_HIGHLIGHT_ROLE)
        if color_str:
            painter.save()
            painter.fillRect(option.rect, QColor(color_str))
            painter.restore()
            # 让父类继续绘制文字，但去掉背景刷避免二次覆盖
            opt = QStyleOptionViewItem(option)
            opt.backgroundBrush = QBrush(QColor(color_str))
            super().paint(painter, opt, index)
        else:
            super().paint(painter, option, index)


class OrderMatrix(QTableWidget):
    """5×10 撤单条件矩阵表"""

    ROWS = 5
    COLS = 10

    def __init__(self, parent=None):
        super().__init__(self.ROWS, self.COLS, parent)
        self.setObjectName("orderMatrix")
        self._delegate = _HighlightDelegate(self)
        self.setItemDelegate(self._delegate)
        self._setup()

    def _setup(self):
        self.horizontalHeader().setVisible(False)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setShowGrid(True)
        self.setAlternatingRowColors(False)

        font = QFont("Microsoft YaHei", 11)
        self.setFont(font)

        for c in range(self.COLS):
            self.setColumnWidth(c, 62)
        for r in range(self.ROWS):
            self.setRowHeight(r, 22)

    def load(self, data: list, highlight_map: dict = None):  # highlight_map: {index: "#rrggbb"}；跳过内容未变的格子，避免全量重绘闪烁
        if highlight_map is None:
            highlight_map = {}
        self.setUpdatesEnabled(False)
        for i, val in enumerate(data[:self.ROWS * self.COLS]):
            r, c = divmod(i, self.COLS)
            text  = str(val) if val != 0 else ""
            color = highlight_map.get(i)
            existing = self.item(r, c)
            if existing:
                old_color = existing.data(_HIGHLIGHT_ROLE)
                if existing.text() == text and (old_color or "") == (color or ""):
                    continue
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if color:
                item.setData(_HIGHLIGHT_ROLE, color)
                item.setForeground(QColor("#ffffff"))
            else:
                item.setData(_HIGHLIGHT_ROLE, None)
                item.setForeground(QColor("#e0e8f0"))
            self.setItem(r, c, item)
        self.setUpdatesEnabled(True)

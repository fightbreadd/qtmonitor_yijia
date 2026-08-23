from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                             QTableWidget, QTableWidgetItem, QAbstractItemView,
                             QSizePolicy, QPushButton, QApplication,
                             QStyledItemDelegate, QStyleOptionViewItem)
from PyQt6.QtCore import Qt, QTimer, QEvent, QObject
from PyQt6.QtGui import QColor, QFont, QBrush, QShortcut, QKeySequence

_FALLBACK_COLOR = "#c0392b"
_HIGHLIGHT_ROLE = Qt.ItemDataRole.UserRole + 1  # 与 OrderMatrix 保持一致

_COL_W  = 64   # 每列宽度（px）
_ROW_H  = 26   # 每行高度（px）
_HDR_H  = 46   # 标题行高度（px）
_PAD    = 20   # 上下左右各边距合计（px）
_MAX_ROWS = 20 # 最多显示行数，超出用滚动条滑动查看


class _HighlightDelegate(QStyledItemDelegate):
    """QSS 会覆盖 setBackground()，用 delegate 直接 paint 背景色。"""

    def paint(self, painter, option, index):
        color_str = index.data(_HIGHLIGHT_ROLE)
        if color_str:
            painter.save()
            painter.fillRect(option.rect, QColor(color_str))
            painter.restore()
            opt = QStyleOptionViewItem(option)
            opt.backgroundBrush = QBrush(QColor(color_str))
            super().paint(painter, opt, index)
        else:
            super().paint(painter, option, index)


class _OutsideClickFilter(QObject):
    """全局事件过滤器：弹窗可见时点击弹窗之外的位置即关闭。"""

    def __init__(self, dialog):
        super().__init__(dialog)
        self._dlg = dialog

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.MouseButtonPress
                and self._dlg.isVisible()):
            w = QApplication.widgetAt(event.globalPosition().toPoint())
            # 点击位置不在弹窗（及其子控件）内 → 关闭
            while w is not None:
                if w is self._dlg:
                    break
                w = w.parentWidget() if hasattr(w, 'parentWidget') else None
            if w is None:
                self._dlg.close()
        return False


class HologramDialog(QDialog):
    """全息逐笔弹窗 — 10 列网格，用户手数高亮"""

    COLS = 10

    def __init__(self, card, parent=None):
        super().__init__(parent)
        self._card = card
        self.setWindowTitle(f"全息 — {card.code}")
        self.setStyleSheet("background-color:#0f1a25; color:#e0e8f0;")
        self._build()
        # 先给一个初始尺寸，_refresh 里会根据实际行数重新计算
        self.resize(self.COLS * _COL_W + _PAD + 4, 400)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(500)
        # Esc 关闭（显式快捷键，避免焦点在表格上时被吞）
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WindowShortcut)
        esc.activated.connect(self.close)
        # 点击弹窗之外关闭
        self._click_filter = _OutsideClickFilter(self)
        QApplication.instance().installEventFilter(self._click_filter)
        self._refresh()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        # 标题行
        hdr = QHBoxLayout()
        self._lbl_title  = QLabel()
        self._lbl_remain = QLabel()
        self._lbl_legend = QLabel()
        for lbl in (self._lbl_title, self._lbl_remain, self._lbl_legend):
            lbl.setStyleSheet("color:#e0e8f0; font-size:13px;")
        hdr.addWidget(self._lbl_title)
        hdr.addStretch()
        hdr.addWidget(self._lbl_remain)
        hdr.addSpacing(20)
        hdr.addWidget(self._lbl_legend)
        hdr.addSpacing(16)
        btn_close = QPushButton("✕")
        btn_close.setFixedSize(28, 28)
        btn_close.setToolTip("关闭")
        btn_close.setStyleSheet(
            "QPushButton{background:#1e3a5f;color:#e0e8f0;border:1px solid #2a4060;"
            "border-radius:4px;font-size:14px;font-weight:bold;}"
            "QPushButton:hover{background:#c0392b;color:#fff;}"
        )
        btn_close.clicked.connect(self.close)
        hdr.addWidget(btn_close)
        lay.addLayout(hdr)

        # 10 列表格
        self._tbl = QTableWidget(0, self.COLS)
        self._tbl.horizontalHeader().setVisible(False)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._tbl.setShowGrid(True)
        self._tbl.setStyleSheet(
            "QTableWidget{background:#0f1a25; gridline-color:#2a4060; border:none;}"
            "QTableWidget::item{padding:1px 3px; border:1px solid #2a4060;}"
        )
        self._tbl.setFont(QFont("WenQuanYi Micro Hei", 10))
        self._tbl.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tbl.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        # 使用 delegate 绕过 QSS 对 setBackground 的覆盖
        self._delegate = _HighlightDelegate(self._tbl)
        self._tbl.setItemDelegate(self._delegate)

        lay.addWidget(self._tbl)

    def _apply_cell_sizes(self, rows):
        """固定列宽行高；高度超出屏幕时压缩表格并启用滚动条，避免弹窗顶出屏幕无法关闭"""
        for c in range(self.COLS):
            self._tbl.setColumnWidth(c, _COL_W)
        for r in range(rows):
            self._tbl.setRowHeight(r, _ROW_H)

        tbl_w = self.COLS * _COL_W + 2
        tbl_h = rows * _ROW_H + 2

        dlg_w = tbl_w + _PAD
        dlg_h = tbl_h + _HDR_H + _PAD

        # 最多显示 _MAX_ROWS 行，且不超出屏幕；超出部分滚动查看
        max_h = min(QApplication.primaryScreen().availableGeometry().height() - 40,
                    _MAX_ROWS * _ROW_H + 2 + _HDR_H + _PAD)
        if dlg_h > max_h:
            dlg_h = max_h
            tbl_h = dlg_h - _HDR_H - _PAD
            self._tbl.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        else:
            self._tbl.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._tbl.setFixedSize(tbl_w, tbl_h)
        self.setFixedSize(dlg_w, dlg_h)

        # 定位到父窗口（主界面）中心
        parent = self.parent()
        if parent:
            geo = parent.geometry()
            x = geo.x() + (geo.width() - dlg_w) // 2
            y = geo.y() + (geo.height() - dlg_h) // 2
            self.move(x, y)
        else:
            screen = QApplication.primaryScreen().availableGeometry()
            self.move(screen.x() + (screen.width()  - dlg_w) // 2,
                      screen.y() + (screen.height() - dlg_h) // 2)

    def _build_vol_color_map(self):
        """构建 vol(int) → (color, usr_name) 映射"""
        vol_color = {}
        usr_vols_detail = getattr(self._card, '_usr_vols_detail', {})
        if usr_vols_detail:
            cm = self._card._color_map()
            for usr_name, vols in usr_vols_detail.items():
                color = cm.get(usr_name, _FALLBACK_COLOR)
                for v in vols:
                    try:
                        vol_color[int(float(v))] = (color, usr_name)
                    except Exception:
                        pass
        else:
            for v in getattr(self._card, '_usr_vols', set()):
                vol_color[int(v)] = (_FALLBACK_COLOR, '')
        return vol_color

    def _refresh(self):
        qx = list(getattr(self._card, '_qx_list', []) or
                  getattr(self._card, '_snap_list', []))
        vol_color = self._build_vol_color_map()

        rows_needed = max(1, (len(qx) + self.COLS - 1) // self.COLS)
        self._tbl.setRowCount(rows_needed)
        self._apply_cell_sizes(rows_needed)

        # 填充（直接覆盖，不需要先清空）
        for i in range(rows_needed * self.COLS):
            r, c = divmod(i, self.COLS)
            if i < len(qx):
                val = qx[i]
                try:
                    v = int(float(val)) if val not in (None, "") else 0
                except Exception:
                    v = 0
                item = QTableWidgetItem(str(val) if val not in (None, "") else "")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if v and v in vol_color:
                    # 用 UserRole 存颜色，delegate 直接 paint，绕过 QSS 覆盖
                    item.setData(_HIGHLIGHT_ROLE, vol_color[v][0])
                    item.setForeground(QColor("#ffffff"))
                else:
                    item.setData(_HIGHLIGHT_ROLE, None)
                    item.setForeground(QColor("#e0e8f0"))
            else:
                item = QTableWidgetItem("")
                item.setData(_HIGHLIGHT_ROLE, None)
            self._tbl.setItem(r, c, item)

        # 剩手
        if vol_color:
            first = next((i for i, val in enumerate(qx)
                          if val not in (None, "") and
                          (lambda x: x in vol_color)(
                              int(float(val)) if val not in (None, "") else 0
                          )), -1)
            target = qx[:first] if first != -1 else qx
        else:
            target = qx
        remaining = sum(int(float(v)) for v in target if v not in (None, ""))

        self._lbl_title.setText(f"<b>{self._card.code}</b>  共 {len(qx)} 条")
        self._lbl_remain.setText(f"剩手: <b style='color:#f44336'>{remaining}</b>")

        # 图例
        seen = {}
        for color, name in vol_color.values():
            if name and name not in seen:
                seen[name] = color
        legend = "  ".join(
            f"<span style='background:{c};color:#fff;padding:1px 6px;'>{n}</span>"
            for n, c in seen.items()
        )
        self._lbl_legend.setText(legend)

    def closeEvent(self, event):
        self._timer.stop()
        app = QApplication.instance()
        if app is not None and getattr(self, '_click_filter', None) is not None:
            app.removeEventFilter(self._click_filter)
            self._click_filter = None
        super().closeEvent(event)

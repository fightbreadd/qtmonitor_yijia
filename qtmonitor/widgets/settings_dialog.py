import json, os
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QComboBox, QSpinBox, QScrollArea, QWidget, QFrame, QMenu
)
from PyQt6.QtCore import Qt, pyqtSignal

_SETTINGS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json")

SELL_STRATEGY_TYPES = ["定时定量", "定时定比例卖出", "低买一量", "委卖跟单", "封单下降比例"]

_DEFAULTS = {
    "confirm_cancel":       True,
    "confirm_sell":         True,
    "strategies":           [{"type": "定时定量", "param1": 2000, "param2": 3000}],
    "default_strategy_idx": 0,
}


def load_settings():
    try:
        with open(_SETTINGS_FILE, "r", encoding="utf-8") as f:
            s = json.load(f)
        for k, v in _DEFAULTS.items():
            s.setdefault(k, v)
        return s
    except Exception:
        return dict(_DEFAULTS)


def save_settings(s):
    try:
        with open(_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[warn] save_settings: {e}")


class SettingsDialog(QDialog):
    settings_saved = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("交易默认设置")
        self.setMinimumSize(640, 500)
        self.setStyleSheet(
            "QDialog{background:#0f1f30;color:#e0e8f0;}"
            "QLabel{color:#e0e8f0;}"
            "QCheckBox{color:#e0e8f0;spacing:6px;}"
            "QCheckBox::indicator{width:14px;height:14px;border:1px solid #4a7090;"
            "border-radius:3px;background:#1a2e45;}"
            "QCheckBox::indicator:checked{background:#1565c0;border-color:#1976d2;}"
            "QComboBox{background:#1e3a5f;color:#e0e8f0;border:1px solid #2a4060;"
            "border-radius:3px;padding:2px 6px;min-height:22px;}"
            "QComboBox::drop-down{border:none;width:18px;}"
            "QComboBox QAbstractItemView{background:#1e3a5f;color:#e0e8f0;"
            "border:1px solid #2a4060;selection-background-color:#2a5080;}"
            "QSpinBox{background:#1e3a5f;color:#e0e8f0;border:1px solid #2a4060;"
            "border-radius:3px;padding:2px 4px;min-height:22px;}"
            "QSpinBox::up-button,QSpinBox::down-button{background:#243e58;border:none;width:14px;}"
            "QPushButton{background:#1e3a5f;color:#e0e8f0;border:1px solid #2a4060;"
            "border-radius:4px;padding:4px 14px;}"
            "QPushButton:hover{background:#2a5080;}"
            "QPushButton#btnSave{background:#1565c0;border-color:#1976d2;}"
            "QPushButton#btnSave:hover{background:#1976d2;}"
            "QScrollArea{border:none;background:transparent;}"
        )
        self._rows = []
        self._build()
        self._load_from_settings()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(12)
        fb_frame = self._card_frame("弹框")
        fb_lay = QHBoxLayout()
        fb_lay.setSpacing(24)
        self._cb_sell   = QCheckBox("手动卖出")
        self._cb_cancel = QCheckBox("手动撤单")
        for cb in (self._cb_sell, self._cb_cancel):
            cb.setStyleSheet("color:#e0e8f0;font-size:13px;spacing:6px;")
        fb_lay.addWidget(self._cb_sell)
        fb_lay.addWidget(self._cb_cancel)
        fb_lay.addStretch()
        fb_frame.layout().addLayout(fb_lay)
        st_frame = self._card_frame("卖策略")
        hdr_lay = QHBoxLayout()
        hdr_lay.setSpacing(8)
        lbl_qs = QLabel("快捷策略")
        lbl_qs.setStyleSheet("color:#e0e8f0;font-size:13px;")
        btn_add = QPushButton("+")
        btn_add.setFixedSize(22, 22)
        btn_add.setStyleSheet(
            "QPushButton{background:#2a5080;color:white;border-radius:11px;"
            "font-weight:bold;font-size:14px;padding:0;border:none;}"
            "QPushButton:hover{background:#3a70b0;}"
        )
        lbl_def = QLabel("默认选中")
        lbl_def.setStyleSheet("color:#8aa0b8;font-size:12px;")
        self._default_cb = QComboBox()
        self._default_cb.setFixedWidth(68)
        hdr_lay.addWidget(lbl_qs)
        hdr_lay.addWidget(btn_add)
        hdr_lay.addSpacing(12)
        hdr_lay.addWidget(lbl_def)
        hdr_lay.addWidget(self._default_cb)
        hdr_lay.addStretch()
        self._strat_container = QWidget()
        self._strat_container.setStyleSheet("background:transparent;")
        self._strat_vlay = QVBoxLayout(self._strat_container)
        self._strat_vlay.setContentsMargins(0, 4, 0, 0)
        self._strat_vlay.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._strat_container)
        scroll.setMinimumHeight(160)
        st_frame.layout().addLayout(hdr_lay)
        st_frame.layout().addWidget(scroll)
        btn_add.clicked.connect(self._show_add_menu)
        root.addWidget(fb_frame)
        root.addWidget(st_frame, 1)
        bot = QHBoxLayout()
        bot.addStretch()
        btn_cancel = QPushButton("取消")
        btn_reset  = QPushButton("重置为默认值")
        btn_save   = QPushButton("保存")
        btn_save.setObjectName("btnSave")
        btn_cancel.setFixedSize(76, 30)
        btn_reset.setFixedSize(100, 30)
        btn_save.setFixedSize(76, 30)
        btn_cancel.clicked.connect(self.reject)
        btn_reset.clicked.connect(self._reset)
        btn_save.clicked.connect(self._do_save)
        bot.addWidget(btn_cancel)
        bot.addWidget(btn_reset)
        bot.addWidget(btn_save)
        root.addLayout(bot)

    def _card_frame(self, title):
        from PyQt6.QtWidgets import QFrame
        frame = QFrame()
        frame.setStyleSheet("QFrame{background:#162840;border-radius:6px;}")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(10)
        lbl = QLabel(title)
        lbl.setStyleSheet("color:#c8d8e8;font-size:13px;font-weight:bold;")
        lay.addWidget(lbl)
        return frame

    def _load_from_settings(self):
        s = load_settings()
        self._cb_sell.setChecked(s.get("confirm_sell", True))
        self._cb_cancel.setChecked(s.get("confirm_cancel", True))
        for strat in s.get("strategies", []):
            self._add_row(strat, rebuild=False)
        self._rebuild_default_cb(s.get("default_strategy_idx", 0))

    def _show_add_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu{background:#1e3a5f;color:#e0e8f0;border:1px solid #2a4060;}"
            "QMenu::item:selected{background:#2a5080;}"
            "QMenu::item{padding:5px 22px;}"
        )
        for st in SELL_STRATEGY_TYPES:
            act = menu.addAction(st)
            act.triggered.connect(lambda _, t=st: self._add_row({"type": t, "param1": 2000, "param2": 3000}))
        src = self.sender()
        menu.exec(src.mapToGlobal(src.rect().bottomLeft()))

    def _add_row(self, strat, rebuild=True):
        row_w = QWidget()
        row_w.setStyleSheet("background:#1a2e45;border-radius:4px;")
        rl = QHBoxLayout(row_w)
        rl.setContentsMargins(8, 4, 8, 4)
        rl.setSpacing(8)
        num_lbl = QLabel(str(len(self._rows) + 1))
        num_lbl.setFixedWidth(22)
        num_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        num_lbl.setStyleSheet("background:#243e58;color:#b0c4d8;border-radius:3px;padding:1px 4px;font-size:11px;")
        type_cb = QComboBox()
        type_cb.addItems(SELL_STRATEGY_TYPES)
        type_cb.setFixedWidth(148)
        if strat.get("type") in SELL_STRATEGY_TYPES:
            type_cb.setCurrentIndex(SELL_STRATEGY_TYPES.index(strat["type"]))
        p1_sb = QSpinBox()
        p1_sb.setRange(0, 999999)
        p1_sb.setValue(strat.get("param1", 2000))
        p1_sb.setFixedWidth(74)
        p1_unit = QLabel("股")
        p1_unit.setStyleSheet("color:#8aa0b8;font-size:12px;")
        p1_unit.setFixedWidth(18)
        p2_sb = QSpinBox()
        p2_sb.setRange(0, 99999)
        p2_sb.setValue(strat.get("param2", 3000))
        p2_sb.setFixedWidth(74)
        p2_unit = QLabel("毫秒")
        p2_unit.setStyleSheet("color:#8aa0b8;font-size:12px;")
        btn_del = QPushButton("−")
        btn_del.setFixedSize(22, 22)
        btn_del.setStyleSheet(
            "QPushButton{background:#7b1d1d;color:white;border-radius:11px;"
            "font-weight:bold;font-size:16px;padding:0;border:none;}"
            "QPushButton:hover{background:#c0392b;}"
        )
        rl.addWidget(num_lbl)
        rl.addWidget(type_cb)
        rl.addWidget(p1_sb)
        rl.addWidget(p1_unit)
        rl.addWidget(p2_sb)
        rl.addWidget(p2_unit)
        rl.addStretch()
        rl.addWidget(btn_del)
        def update_units(stype):
            need_p2 = stype in ("定时定量", "定时定比例卖出", "封单下降比例")
            p2_sb.setVisible(need_p2)
            p2_unit.setVisible(need_p2)
            if stype == "定时定量":
                p1_unit.setText("股"); p1_sb.setRange(0, 999999)
            elif stype in ("定时定比例卖出", "封单下降比例"):
                p1_unit.setText("%"); p1_sb.setRange(1, 100)
                if p1_sb.value() > 100: p1_sb.setValue(50)
            else:
                p1_unit.setText("手"); p1_sb.setRange(0, 999999)
        type_cb.currentTextChanged.connect(update_units)
        update_units(strat.get("type", "定时定量"))
        row_info = {"widget": row_w, "num_lbl": num_lbl, "type_cb": type_cb, "p1_sb": p1_sb, "p2_sb": p2_sb}
        self._rows.append(row_info)
        self._strat_vlay.addWidget(row_w)
        def on_del():
            self._del_row(row_info)
        btn_del.clicked.connect(on_del)
        if rebuild:
            self._rebuild_default_cb(self._default_cb.currentIndex())

    def _del_row(self, row_info):
        if row_info not in self._rows:
            return
        self._rows.remove(row_info)
        row_info["widget"].setParent(None)
        row_info["widget"].deleteLater()
        for i, ri in enumerate(self._rows):
            ri["num_lbl"].setText(str(i + 1))
        self._rebuild_default_cb(self._default_cb.currentIndex())

    def _rebuild_default_cb(self, keep_idx=0):
        self._default_cb.blockSignals(True)
        self._default_cb.clear()
        for i in range(len(self._rows)):
            self._default_cb.addItem(str(i + 1))
        idx = min(keep_idx, max(0, len(self._rows) - 1))
        if self._default_cb.count():
            self._default_cb.setCurrentIndex(idx)
        self._default_cb.blockSignals(False)

    def _reset(self):
        for ri in list(self._rows):
            ri["widget"].setParent(None); ri["widget"].deleteLater()
        self._rows.clear()
        self._cb_sell.setChecked(True)
        self._cb_cancel.setChecked(True)
        self._add_row({"type": "定时定量", "param1": 2000, "param2": 3000})

    def _do_save(self):
        strategies = [{"type": ri["type_cb"].currentText(), "param1": ri["p1_sb"].value(), "param2": ri["p2_sb"].value()} for ri in self._rows]
        s = {"confirm_sell": self._cb_sell.isChecked(), "confirm_cancel": self._cb_cancel.isChecked(), "strategies": strategies, "default_strategy_idx": self._default_cb.currentIndex()}
        save_settings(s)
        self.settings_saved.emit(s)
        self.accept()

"""打板策略面板（买入界面子 Tab）。

卡片式管理：创建卡片 → 配置参数 → 启动/停止 → 删除。
数据层：data.board_strategy（状态存 10.0.0.5 db=1，指令走 data.ctrl.send）。
"""

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QPushButton, QLineEdit, QComboBox,
                             QCheckBox, QScrollArea, QFrame, QMessageBox)
from PyQt6.QtCore import Qt, QTimer

from data import board_strategy as bs

_EDIT_STYLE = ("background:#0d1b26; color:#e0e8f0; border:1px solid #2a4060;"
               "border-radius:3px; padding:2px 4px; font-size:12px;")
_LBL_STYLE = "color:#b0c4d8; font-size:12px;"
_ENA_STYLE = "color:#e0e8f0; font-size:12px;"
_BADGE = {  # status -> (text, color)
    bs.ST_RUNNING: ("运行中", "#27ae60"),
    bs.ST_STOPPED: ("已停止", "#e67e22"),
    bs.ST_CREATED: ("创建中", "#2980b9"),
    bs.ST_DELETED: ("已删除", "#7f8c8d"),
}
# 撤单参数区行定义：(标题, enable 字段, [(值字段, 单位, 宽度)], )
_PARAM_ROWS = [
    ("防爆头",       "b1vol_enable",      [("b1vol_sec", "秒", 55), ("b1vol_wan", "万", 60)]),
    ("r1r2",         "r1r2_enable",       [("r1r2_wan", "万", 50), ("r1r2_extreme", "万", 60)]),
    ("买一量下降",   "b1vol_drop_enable", [("b1vol_drop", "%", 45), ("b1vol_drop_extreme", "万", 60)]),
    ("成交撤单",     "deal_enable",       [("deal_sec", "秒", 55)]),
    ("总封单量",     "totalvol_enable",   [("totalvol_wan", "万", 60), ("totalvol_sec", "秒", 50)]),
    ("大额卖单",     "bigsell_enable",    [("big_sell_sec", "秒", 55), ("big_sell_wan", "万", 55),
                                           ("big_sell_front_wan", "万", 60), ("big_sell_vol", "", 45)]),
]
_CANCEL_KEYS = [k for row in _PARAM_ROWS for k in
                ([row[1]] + [f for f, _, _ in row[2]])]


def _num(text):
    """解析数字输入，优先 int。"""
    try:
        f = float(str(text).strip())
        return int(f) if f == int(f) else f
    except (TypeError, ValueError):
        return 0


class BoardCard(QFrame):
    """单只股票的打板策略卡片。"""

    def __init__(self, code: str, info: dict, presets: list,
                 accounts: dict, panel, parent=None):
        super().__init__(parent)
        self.code = code
        self.info = info
        self.presets = presets
        self.panel = panel
        self._running = False
        self._account_rows = {}   # aid -> (QCheckBox, QLineEdit)
        self._fields = {}         # 参数名 -> QLineEdit
        self._enables = {}        # 参数名 -> QCheckBox
        self._build(accounts)
        self.apply_preset(0)

    # ── UI ───────────────────────────────────────────────────────

    def _mk_edit(self, width=60, text=""):
        e = QLineEdit(str(text))
        e.setStyleSheet(_EDIT_STYLE)
        e.setFixedWidth(width)
        e.setFixedHeight(22)
        return e

    def _build(self, accounts: dict):
        self.setStyleSheet("BoardCard{background:#16283a; border:1px solid #2a4060;"
                           "border-radius:4px;}")
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 4, 8, 6)
        root.setSpacing(3)

        # 头部
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        name = QLabel(f"{self.info.get('name', self.code)}  {self.code}")
        name.setStyleSheet("color:#e0e8f0; font-size:13px; font-weight:bold;")
        self._lbl_up = QLabel(f"涨停 {self.info.get('uplimit', 0.0):.2f}")
        self._lbl_up.setStyleSheet("color:#f44336; font-size:12px;")
        self._lbl_status = QLabel("创建中")
        self._lbl_status.setStyleSheet(self._badge_style(bs.ST_CREATED))
        self._btn_toggle = QPushButton("启动")
        self._btn_toggle.setFixedSize(56, 24)
        self._btn_toggle.setStyleSheet(self._btn_style("#1565c0"))
        self._btn_toggle.clicked.connect(self._on_toggle)
        btn_del = QPushButton("删除")
        btn_del.setFixedSize(56, 24)
        btn_del.setStyleSheet(self._btn_style("#c0392b"))
        btn_del.clicked.connect(self._on_delete)
        hdr.addWidget(name)
        hdr.addWidget(self._lbl_up)
        hdr.addStretch()
        hdr.addWidget(self._lbl_status)
        hdr.addWidget(self._btn_toggle)
        hdr.addWidget(btn_del)
        root.addLayout(hdr)

        # 策略行
        srow = QHBoxLayout()
        srow.setSpacing(6)
        lbl = QLabel("策略:")
        lbl.setStyleSheet(_LBL_STYLE)
        self._combo = QComboBox()
        self._combo.setStyleSheet(_EDIT_STYLE)
        for p in self.presets:
            self._combo.addItem(p.get("name", p.get("type", "?")))
        self._combo.currentIndexChanged.connect(self.apply_preset)
        lbl2 = QLabel("买入金额(万股):")
        lbl2.setStyleSheet(_LBL_STYLE)
        self._str_vol = self._mk_edit(55)
        srow.addWidget(lbl)
        srow.addWidget(self._combo)
        srow.addSpacing(10)
        srow.addWidget(lbl2)
        srow.addWidget(self._str_vol)
        srow.addStretch()
        root.addLayout(srow)

        # 账户金额区（3 列 x 2 行网格，避免超出面板宽度）
        agrid = QGridLayout()
        agrid.setSpacing(4)
        agrid.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("账户(万):")
        lbl.setStyleSheet(_LBL_STYLE)
        agrid.addWidget(lbl, 0, 0)
        for i, (aid, aname) in enumerate(accounts.items()):
            cb = QCheckBox(str(aname))
            cb.setStyleSheet(_ENA_STYLE)
            edit = self._mk_edit(45)
            r, c = divmod(i, 3)
            agrid.addWidget(cb, r, c * 2 + 1)
            agrid.addWidget(edit, r, c * 2 + 2)
            self._account_rows[aid] = (cb, edit)
        agrid.setColumnStretch(7, 1)
        root.addLayout(agrid)

        # 撤单参数区
        grid = QGridLayout()
        grid.setSpacing(3)
        grid.setContentsMargins(0, 2, 0, 0)
        for r, (title, ena_key, fields) in enumerate(_PARAM_ROWS):
            cb = QCheckBox(title)
            cb.setStyleSheet(_ENA_STYLE)
            grid.addWidget(cb, r, 0)
            self._enables[ena_key] = cb
            col = 1
            for fname, unit, width in fields:
                edit = self._mk_edit(width)
                grid.addWidget(edit, r, col)
                col += 1
                self._fields[fname] = edit
                if unit:
                    u = QLabel(unit)
                    u.setStyleSheet(_LBL_STYLE)
                    grid.addWidget(u, r, col)
                    col += 1
        grid.setColumnStretch(col, 1)   # 参数左对齐，余量留在右侧
        root.addLayout(grid)

    @staticmethod
    def _btn_style(color):
        return (f"QPushButton{{background:{color}; color:#fff; border:none;"
                "border-radius:3px; font-size:12px;}"
                f"QPushButton:hover{{background:{color}; opacity:0.85;}}")

    @staticmethod
    def _badge_style(status):
        color = _BADGE.get(status, ("未知", "#7f8c8d"))[1]
        return (f"background:{color}; color:#fff; border-radius:3px;"
                "padding:1px 8px; font-size:11px; font-weight:bold;")

    # ── 预设与参数收集 ───────────────────────────────────────────

    def apply_preset(self, idx: int):
        if idx < 0 or idx >= len(self.presets):
            return
        p = self.presets[idx]
        self._str_vol.setText(str(p.get("str_vol", "")))
        for key in _CANCEL_KEYS:
            val = p.get(key)
            if key in self._enables:
                self._enables[key].setChecked(bool(val))
            elif key in self._fields and val is not None:
                self._fields[key].setText(str(val))
        amounts = p.get("accounts") or {}
        checked = p.get("accountChecked") or {}
        for aid, (cb, edit) in self._account_rows.items():
            if str(aid) in amounts:
                edit.setText(str(amounts[str(aid)]))
            if str(aid) in checked:
                cb.setChecked(bool(checked[str(aid)]))

    def collect(self):
        """收集并校验参数，返回 (strategy_type, str_vol, amount_map, cancel_params)。"""
        p = self.presets[self._combo.currentIndex()]
        strategy_type = p.get("type", "buy1_vol")
        str_vol = _num(self._str_vol.text())
        if str_vol <= 0:
            raise ValueError("买入金额(万股)必须大于 0")

        amount_map = {}
        for aid, (cb, edit) in self._account_rows.items():
            if cb.isChecked():
                wan = _num(edit.text())
                if wan <= 0:
                    raise ValueError(f"账户 {aid} 金额必须大于 0")
                amount_map[aid] = wan
        if not amount_map:
            raise ValueError("请至少勾选一个账户并填写金额")

        cancel_params = {}
        for key in _CANCEL_KEYS:
            if key in self._enables:
                cancel_params[key] = 1 if self._enables[key].isChecked() else 0
            else:
                cancel_params[key] = _num(self._fields[key].text())
        return strategy_type, str_vol, amount_map, cancel_params

    # ── 状态刷新 ─────────────────────────────────────────────────

    def refresh_state(self, entries: list):
        by_acc = {e.get("account_id"): e for e in entries}
        # 同步账户勾选/金额（运行中的账户强制勾选）
        for aid, e in by_acc.items():
            if aid in self._account_rows:
                cb, edit = self._account_rows[aid]
                params = e.get("params") or {}
                am = params.get("amount_map") or {}
                if str(aid) in am:
                    edit.setText(str(am[str(aid)]))
        statuses = [e.get("status", bs.ST_CREATED) for e in entries]
        self._running = any(s == bs.ST_RUNNING for s in statuses)
        if self._running:
            agg = bs.ST_RUNNING
        elif all(s == bs.ST_STOPPED for s in statuses):
            agg = bs.ST_STOPPED
        else:
            agg = bs.ST_CREATED
        text, _ = _BADGE.get(agg, ("未知", ""))
        self._lbl_status.setText(text)
        self._lbl_status.setStyleSheet(self._badge_style(agg))
        self._btn_toggle.setText("停止" if self._running else "启动")
        self._btn_toggle.setStyleSheet(
            self._btn_style("#e67e22" if self._running else "#1565c0"))
        self._set_inputs_enabled(not self._running)
        # 恢复运行中卡片的参数到界面
        for e in entries:
            params = e.get("params")
            if params:
                self._fill_params(params)
                break

    def _fill_params(self, params: dict):
        bt = params.get("board_type")
        for i, p in enumerate(self.presets):
            if bs.BOARD_TYPES.get(p.get("type")) == bt:
                self._combo.setCurrentIndex(i)
                break
        if params.get("str_vol") is not None:
            self._str_vol.setText(str(params["str_vol"]))
        for key in _CANCEL_KEYS:
            if key not in params:
                continue
            if key in self._enables:
                self._enables[key].setChecked(bool(params[key]))
            elif key in self._fields:
                self._fields[key].setText(str(params[key]))

    def _set_inputs_enabled(self, enabled: bool):
        self._combo.setEnabled(enabled)
        self._str_vol.setEnabled(enabled)
        for cb, edit in self._account_rows.values():
            cb.setEnabled(enabled)
            edit.setEnabled(enabled)
        for cb in self._enables.values():
            cb.setEnabled(enabled)
        for edit in self._fields.values():
            edit.setEnabled(enabled)

    # ── 按钮动作 ─────────────────────────────────────────────────

    def _on_toggle(self):
        if self._running:
            self._do_stop()
        else:
            self._do_start()

    def _do_start(self):
        try:
            strategy_type, str_vol, amount_map, cancel_params = self.collect()
        except ValueError as e:
            QMessageBox.warning(self.window(), "参数错误", str(e))
            return
        uplimit = self.info.get("uplimit", 0.0)
        if uplimit <= 0:
            QMessageBox.warning(self.window(), "参数错误",
                                "涨停价无效，无法换算买入股数")
            return
        names = self.panel.account_names()
        lines = [f"股票：{self.info.get('name', self.code)} {self.code}",
                 f"策略：{self._combo.currentText()}  买入金额: {str_vol} 万股",
                 "账户："]
        for aid, wan in amount_map.items():
            vol = bs.wan_to_vol(wan, uplimit)
            lines.append(f"  {names.get(aid, aid)}: {wan} 万 ≈ {vol} 股")
        lines.append("\n确认启动打板策略？")
        if not self.panel.confirm("启动确认", "\n".join(lines)):
            return
        try:
            bs.start(self.code, strategy_type, str_vol, amount_map, cancel_params)
        except Exception as e:
            QMessageBox.critical(self.window(), "启动失败", str(e))

    def _do_stop(self):
        if not self.panel.confirm("停止确认",
                                  f"确认停止 {self.info.get('name', self.code)} "
                                  f"{self.code} 的打板策略？"):
            return
        try:
            states = bs.get_all_states().get(self.code, {})
            aids = [e.get("account_id") for e in states.get("entries", [])
                    if e.get("status") == bs.ST_RUNNING]
            if aids:
                bs.stop(self.code, aids)
        except Exception as e:
            QMessageBox.critical(self.window(), "停止失败", str(e))

    def _on_delete(self):
        if not self.panel.confirm("删除确认",
                                  f"确认删除 {self.info.get('name', self.code)} "
                                  f"{self.code} 的策略卡片？"):
            return
        try:
            bs.delete_card(self.code)
        except Exception as e:
            QMessageBox.critical(self.window(), "删除失败", str(e))
            return
        self.panel.remove_card(self.code)


class BoardStrategyPanel(QWidget):
    """打板策略 Tab：卡片列表 + 创建入口。"""

    def __init__(self, accounts_provider, parent=None):
        super().__init__(parent)
        self._accounts_provider = accounts_provider  # callable -> {aid: name}
        self._cards = {}          # code -> BoardCard
        self._presets = bs.load_board_presets()

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # 创建行
        top = QHBoxLayout()
        top.setSpacing(6)
        lbl = QLabel("股票代码:")
        lbl.setStyleSheet(_LBL_STYLE)
        self._code_edit = QLineEdit()
        self._code_edit.setPlaceholderText("输入6位代码，如 002548")
        self._code_edit.setStyleSheet(_EDIT_STYLE)
        self._code_edit.setFixedWidth(160)
        self._code_edit.setFixedHeight(24)
        self._code_edit.setMaxLength(6)
        btn_create = QPushButton("创建卡片")
        btn_create.setFixedSize(80, 24)
        btn_create.setStyleSheet(BoardCard._btn_style("#1565c0"))
        btn_create.clicked.connect(self._on_create)
        top.addWidget(lbl)
        top.addWidget(self._code_edit)
        top.addWidget(btn_create)
        top.addStretch()
        root.addLayout(top)

        # 卡片滚动区
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        self._vlay = QVBoxLayout(container)
        self._vlay.setContentsMargins(0, 0, 0, 0)
        self._vlay.setSpacing(6)
        self._vlay.addStretch()
        scroll.setWidget(container)
        root.addWidget(scroll, 1)

        self._restore_cards()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_states)
        self._timer.start(5000)

    # ── 工具 ─────────────────────────────────────────────────────

    def account_names(self) -> dict:
        try:
            return self._accounts_provider() or {}
        except Exception:
            return {}

    def confirm(self, title: str, text: str) -> bool:
        msg = QMessageBox(self.window())
        msg.setWindowTitle(title)
        msg.setText(text)
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok |
                               QMessageBox.StandardButton.Cancel)
        msg.setDefaultButton(QMessageBox.StandardButton.Ok)
        msg.setStyleSheet(
            "QMessageBox{background-color:white;} "
            "QLabel{color:#333;font-size:13px;} "
            "QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;"
            "border-radius:3px;padding:4px 16px;min-width:60px;} "
            "QPushButton:default{background:#1565c0;color:white;border:none;}")
        return msg.exec() == QMessageBox.StandardButton.Ok

    # ── 卡片管理 ─────────────────────────────────────────────────

    def _on_create(self):
        code = self._code_edit.text().strip()
        if not (code.isdigit() and len(code) == 6):
            QMessageBox.warning(self.window(), "代码错误", "请输入 6 位数字股票代码")
            return
        if code in self._cards:
            QMessageBox.information(self.window(), "提示", f"{code} 卡片已存在")
            return
        accounts = self.account_names()
        if not accounts:
            QMessageBox.warning(self.window(), "无账户", "未获取到可用账户列表")
            return
        try:
            info = bs.create_card(code, list(accounts.keys()))
        except Exception as e:
            QMessageBox.critical(self.window(), "创建失败", str(e))
            return
        self._add_card(code, info)
        self._code_edit.clear()

    def _add_card(self, code: str, info: dict) -> BoardCard:
        card = BoardCard(code, info, self._presets, self.account_names(), self)
        self._cards[code] = card
        self._vlay.insertWidget(self._vlay.count() - 1, card)
        return card

    def remove_card(self, code: str):
        card = self._cards.pop(code, None)
        if card:
            self._vlay.removeWidget(card)
            card.deleteLater()

    def _restore_cards(self):
        """启动时从 Redis 恢复未完全删除的卡片。"""
        for code, data in bs.get_all_states().items():
            entries = data.get("entries", [])
            if not entries or all(e.get("status") == bs.ST_DELETED for e in entries):
                continue
            card = self._add_card(code, data.get("info", {}))
            card.refresh_state(entries)

    def _refresh_states(self):
        states = bs.get_all_states()
        # ── 已报单自动清理（对齐 Web 终端 §4.12.4）：──────────────
        # 活跃集合中的股票一旦出现可撤买入委托，说明已报单，清理卡片
        if states:
            try:
                from data.connection_pool import get_mongo
                from data.live_data import load_orders
                ust = get_mongo()["UST_Cloud"]
                active = set(states.keys())
                ordered = {o.get('code') for o in load_orders(ust, side=1)
                           if o.get('cancelable') and o.get('code') in active}
                for code in ordered:
                    if code in states:
                        bs.mark_ordered(code)
                        states.pop(code, None)
                        self.remove_card(code)
            except Exception as e:
                print(f"[board] 已报单检测失败: {e}")
        for code, card in list(self._cards.items()):
            data = states.get(code)
            if not data:
                continue
            card.refresh_state(data.get("entries", []))

"""定价买入面板（买入界面 - 手动买入子 Tab）。

卡片式管理：创建卡片 → 配置参数 → 确认执行/启动/停止 → 删除。
数据层：data.priced_buy（状态存 10.0.0.5 db=1，指令走 data.ctrl.send）。
对齐 Web 终端 §4.8 / §4.11。
"""

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QPushButton, QLineEdit, QComboBox,
                             QCheckBox, QScrollArea, QFrame, QMessageBox)
from PyQt6.QtCore import Qt, QTimer

from data import priced_buy as pb
from data.board_strategy import ST_RUNNING, ST_STOPPED, ST_CREATED, ST_DELETED
from widgets.board_strategy_panel import _EDIT_STYLE, _LBL_STYLE, _ENA_STYLE, _num

_BADGE = {  # status -> (text, color)
    ST_RUNNING: ("运行中", "#27ae60"),
    ST_STOPPED: ("已停止", "#e67e22"),
    ST_CREATED: ("创建中", "#2980b9"),
    ST_DELETED: ("已删除", "#7f8c8d"),
}


class PricedBuyCard(QFrame):
    """单只股票的定价买入卡片（手动买入 / 定时定量买入）。"""

    def __init__(self, code: str, info: dict, presets: list,
                 accounts: dict, panel, parent=None):
        super().__init__(parent)
        self.code = code
        self.info = info
        self.presets = presets
        self.panel = panel
        self._running = False
        self._account_rows = {}   # aid -> (QCheckBox, QLineEdit)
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
        self.setStyleSheet("PricedBuyCard{background:#16283a; border:1px solid #2a4060;"
                           "border-radius:4px;}")
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 4, 8, 6)
        root.setSpacing(3)

        # 头部
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        name = QLabel(f"{self.info.get('name', self.code)}  {self.code}")
        name.setStyleSheet("color:#e0e8f0; font-size:13px; font-weight:bold;")
        self._lbl_pr = QLabel(f"最新 {self.info.get('last_pr', 0.0):.2f}")
        self._lbl_pr.setStyleSheet("color:#f44336; font-size:12px;")
        self._lbl_status = QLabel("创建中")
        self._lbl_status.setStyleSheet(self._badge_style(ST_CREATED))
        self._btn_toggle = QPushButton("确认")
        self._btn_toggle.setFixedSize(56, 24)
        self._btn_toggle.setStyleSheet(self._btn_style("#1565c0"))
        self._btn_toggle.clicked.connect(self._on_toggle)
        btn_del = QPushButton("删除")
        btn_del.setFixedSize(56, 24)
        btn_del.setStyleSheet(self._btn_style("#c0392b"))
        btn_del.clicked.connect(self._on_delete)
        hdr.addWidget(name)
        hdr.addWidget(self._lbl_pr)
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
        # combo 本体按内容自适应宽度
        self._combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents)
        # 下拉弹窗默认只有 combo 那么宽，长文本会被省略号截断（如“定时...买入”）；
        # 按最长选项文本 + 余量设置弹窗最小宽度，保证完整显示
        fm = self._combo.fontMetrics()
        max_w = max(fm.horizontalAdvance(self._combo.itemText(i))
                    for i in range(self._combo.count()))
        self._combo.view().setMinimumWidth(max_w + 40)
        self._combo.currentIndexChanged.connect(self.apply_preset)
        srow.addWidget(lbl)
        srow.addWidget(self._combo)
        srow.addSpacing(10)
        lbl2 = QLabel("价格(元):")
        lbl2.setStyleSheet(_LBL_STYLE)
        self._price = self._mk_edit(70)
        srow.addWidget(lbl2)
        srow.addWidget(self._price)
        srow.addStretch()
        root.addLayout(srow)

        # 定时定量参数行
        frow = QHBoxLayout()
        frow.setSpacing(6)
        self._fix_widgets = []
        for text, w in (("每笔数量(股):", self._mk_edit(70)),
                        ("间隔(毫秒):", self._mk_edit(65))):
            lb = QLabel(text)
            lb.setStyleSheet(_LBL_STYLE)
            frow.addWidget(lb)
            frow.addWidget(w)
            self._fix_widgets.extend([lb, w])
        self._each_vol, self._interval_ms = self._fix_widgets[1], self._fix_widgets[3]
        lbl3 = QLabel("跟盘档位:")
        lbl3.setStyleSheet(_LBL_STYLE)
        self._follow = QComboBox()
        self._follow.setStyleSheet(_EDIT_STYLE)
        self._follow.addItems([f"卖{i}" for i in range(1, 11)])
        frow.addWidget(lbl3)
        frow.addWidget(self._follow)
        self._fix_widgets.extend([lbl3, self._follow])
        frow.addStretch()
        root.addLayout(frow)

        # 账户金额区（3 列网格）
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

    def _is_fix_time(self) -> bool:
        p = self.presets[self._combo.currentIndex()]
        return p.get("type") == "fix_time"

    def apply_preset(self, idx: int):
        if idx < 0 or idx >= len(self.presets):
            return
        p = self.presets[idx]
        is_fix = p.get("type") == "fix_time"
        for w in self._fix_widgets:
            w.setVisible(is_fix)
        if p.get("price"):
            self._price.setText(str(p["price"]))
        elif p.get("priceType") == "up_limit" and self.info.get("uplimit"):
            self._price.setText(str(self.info["uplimit"]))
        if is_fix:
            self._each_vol.setText(str(p.get("each_vol", "")))
            self._interval_ms.setText(str(p.get("interval_ms", "")))
            self._follow.setCurrentIndex(max(0, min(9, int(p.get("follow", 1)) - 1)))
        amounts = p.get("accounts") or {}
        checked = p.get("accountChecked") or {}
        for aid, (cb, edit) in self._account_rows.items():
            if str(aid) in amounts:
                edit.setText(str(amounts[str(aid)]))
            if str(aid) in checked:
                cb.setChecked(bool(checked[str(aid)]))
        self._btn_toggle.setText("停止" if self._running else
                                 ("启动" if is_fix else "确认"))

    def collect(self):
        """收集并校验参数，返回 (buy_type, price, amount_map, extra)。"""
        p = self.presets[self._combo.currentIndex()]
        buy_type = p.get("type", "hand")
        price = _num(self._price.text())
        if price <= 0:
            raise ValueError("价格必须大于 0")

        amount_map = {}
        for aid, (cb, edit) in self._account_rows.items():
            if cb.isChecked():
                wan = _num(edit.text())
                if wan <= 0:
                    raise ValueError(f"账户 {aid} 金额必须大于 0")
                amount_map[aid] = wan
        if not amount_map:
            raise ValueError("请至少勾选一个账户并填写金额")

        extra = {}
        if buy_type == "fix_time":
            extra['each_vol'] = _num(self._each_vol.text())
            extra['interval_ms'] = _num(self._interval_ms.text())
            extra['follow'] = self._follow.currentIndex() + 1
            if extra['each_vol'] <= 0 or extra['interval_ms'] <= 0:
                raise ValueError("定时定量买入的每笔数量和间隔必须大于 0")
        return buy_type, float(price), amount_map, extra

    # ── 状态刷新 ─────────────────────────────────────────────────

    def refresh_state(self, entries: list):
        by_acc = {e.get("account_id"): e for e in entries}
        for aid, e in by_acc.items():
            if aid in self._account_rows:
                cb, edit = self._account_rows[aid]
                params = e.get("params") or {}
                if params.get("buy_type") == pb.BUY_TYPES['fix_time'] and params.get("vol"):
                    price = params.get("price", 0)
                    if price:
                        edit.setText(str(round(params["vol"] * price / 10000, 2)))
        statuses = [e.get("status", ST_CREATED) for e in entries]
        self._running = any(s == ST_RUNNING for s in statuses)
        if self._running:
            agg = ST_RUNNING
        elif all(s == ST_STOPPED for s in statuses):
            agg = ST_STOPPED
        else:
            agg = ST_CREATED
        text, _ = _BADGE.get(agg, ("未知", ""))
        self._lbl_status.setText(text)
        self._lbl_status.setStyleSheet(self._badge_style(agg))
        is_fix = self._is_fix_time()
        self._btn_toggle.setText("停止" if (self._running and is_fix)
                                 else ("启动" if is_fix else "确认"))
        self._btn_toggle.setStyleSheet(
            self._btn_style("#e67e22" if (self._running and is_fix) else "#1565c0"))
        self._set_inputs_enabled(not self._running)
        # 恢复运行中卡片的参数到界面
        for e in entries:
            params = e.get("params")
            if params:
                self._fill_params(params)
                break

    def _fill_params(self, params: dict):
        if params.get("buy_type") == pb.BUY_TYPES['fix_time']:
            for i, p in enumerate(self.presets):
                if p.get("type") == "fix_time":
                    self._combo.setCurrentIndex(i)
                    break
            if params.get("price"):
                self._price.setText(str(params["price"]))
            self._each_vol.setText(str(params.get("each_vol", "")))
            self._interval_ms.setText(str(params.get("interval_ms", "")))
            self._follow.setCurrentIndex(max(0, min(9, int(params.get("follow", 1)) - 1)))

    def _set_inputs_enabled(self, enabled: bool):
        self._combo.setEnabled(enabled)
        self._price.setEnabled(enabled)
        self._each_vol.setEnabled(enabled)
        self._interval_ms.setEnabled(enabled)
        self._follow.setEnabled(enabled)
        for cb, edit in self._account_rows.values():
            cb.setEnabled(enabled)
            edit.setEnabled(enabled)

    # ── 按钮动作 ─────────────────────────────────────────────────

    def _on_toggle(self):
        if self._running and self._is_fix_time():
            self._do_stop()
        else:
            self._do_start()

    def _do_start(self):
        try:
            buy_type, price, amount_map, extra = self.collect()
        except ValueError as e:
            QMessageBox.warning(self.window(), "参数错误", str(e))
            return
        names = self.panel.account_names()
        vols = pb.preview(self.code, price, amount_map)
        lines = [f"股票：{self.info.get('name', self.code)} {self.code}",
                 f"策略：{self._combo.currentText()}  价格: {price} 元",
                 "账户："]
        for aid, wan in amount_map.items():
            lines.append(f"  {names.get(aid, aid)}: {wan} 万 ≈ {vols.get(aid, 0)} 股")
        if buy_type == "fix_time":
            lines.append(f"每笔 {extra['each_vol']} 股 / 间隔 {extra['interval_ms']} ms"
                         f" / 跟盘 卖{extra['follow']}")
            lines.append("\n确认启动定时定量买入？")
        else:
            lines.append("\n确认执行手动买入？")
        if not self.panel.confirm("买入确认", "\n".join(lines)):
            return
        try:
            if buy_type == "fix_time":
                pb.start_fix_time(self.code, price, extra['each_vol'],
                                  extra['interval_ms'], extra['follow'], amount_map)
            else:
                pb.manual_buy(self.code, self.info.get('name', self.code),
                              price, amount_map)
        except Exception as e:
            QMessageBox.critical(self.window(), "执行失败", str(e))

    def _do_stop(self):
        if not self.panel.confirm("停止确认",
                                  f"确认停止 {self.info.get('name', self.code)} "
                                  f"{self.code} 的定时定量买入？"):
            return
        try:
            states = pb.get_all_states().get(self.code, {})
            aids = [e.get("account_id") for e in states.get("entries", [])
                    if e.get("status") == ST_RUNNING]
            if aids:
                pb.stop_fix_time(self.code, aids)
        except Exception as e:
            QMessageBox.critical(self.window(), "停止失败", str(e))

    def _on_delete(self):
        if not self.panel.confirm("删除确认",
                                  f"确认删除 {self.info.get('name', self.code)} "
                                  f"{self.code} 的策略卡片？"):
            return
        try:
            pb.delete_card(self.code)
        except Exception as e:
            QMessageBox.critical(self.window(), "删除失败", str(e))
            return
        self.panel.remove_card(self.code)


class PricedBuyPanel(QWidget):
    """手动买入 Tab：定价买入卡片列表 + 创建入口。"""

    def __init__(self, accounts_provider, parent=None):
        super().__init__(parent)
        self._accounts_provider = accounts_provider  # callable -> {aid: name}
        self._cards = {}          # code -> PricedBuyCard
        self._presets = pb.load_priced_presets()

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # 创建行
        top = QHBoxLayout()
        top.setSpacing(6)
        lbl = QLabel("股票代码:")
        lbl.setStyleSheet(_LBL_STYLE)
        self._code_edit = QLineEdit()
        self._code_edit.setPlaceholderText("输入6位代码，如 600519")
        self._code_edit.setStyleSheet(_EDIT_STYLE)
        self._code_edit.setFixedWidth(160)
        self._code_edit.setFixedHeight(24)
        self._code_edit.setMaxLength(6)
        btn_create = QPushButton("创建卡片")
        btn_create.setFixedSize(80, 24)
        btn_create.setStyleSheet(PricedBuyCard._btn_style("#1565c0"))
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
            info = pb.create_card(code, list(accounts.keys()))
        except Exception as e:
            QMessageBox.critical(self.window(), "创建失败", str(e))
            return
        self._add_card(code, info)
        self._code_edit.clear()

    def _add_card(self, code: str, info: dict) -> PricedBuyCard:
        card = PricedBuyCard(code, info, self._presets, self.account_names(), self)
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
        for code, data in pb.get_all_states().items():
            entries = data.get("entries", [])
            if not entries or all(e.get("status") == ST_DELETED for e in entries):
                continue
            card = self._add_card(code, data.get("info", {}))
            card.refresh_state(entries)

    def _refresh_states(self):
        states = pb.get_all_states()
        for code, card in list(self._cards.items()):
            data = states.get(code)
            if not data:
                continue
            card.refresh_state(data.get("entries", []))

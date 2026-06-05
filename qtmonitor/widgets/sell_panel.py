from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QComboBox, QDoubleSpinBox, QSpinBox,
                             QRadioButton, QAbstractSpinBox, QMenu, QMessageBox,
                             QButtonGroup)
from PyQt6.QtCore import Qt, QEvent
from data.ctrl import send as _send_ctrl, set_status as _set_status


class SellPanel(QWidget):
    def __init__(self, sell_stock, past_hold, parent=None):
        super().__init__(parent)
        self.setObjectName("sellFormArea")
        self._sell_stock = sell_stock
        self._past_hold  = past_hold
        self._current_sell_code  = sell_stock.get("code", "")
        self._selected_sell_user = None
        self._strategies = []
        self._uplimit   = sell_stock.get("uplimit", 9999.0)
        self._downlimit = sell_stock.get("downlimit", 0.0)
        self._build()
        self._refresh_strategies_from_settings()
        self._auto_sell_active = False
        self._manual_sell_active = False
        self._auto_sell_accounts = {}
        self._manual_sell_accounts = {}
        self._last_auto_stype = ""
        self._last_manual_stype = ""

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(5)

        header = QWidget()
        header.setObjectName("sellHeaderBar")
        hlay = QHBoxLayout(header)
        hlay.setContentsMargins(8, 4, 8, 4)
        hlay.setSpacing(8)
        self._sell_name_lbl = QLabel(f"{self._sell_stock['name']}  {self._sell_stock['code']}")
        self._sell_name_lbl.setObjectName("sellStockName")
        uplimit_btn = QPushButton("一键涨停卖")
        uplimit_btn.setObjectName("btnUplimitSell")
        uplimit_btn.setFixedHeight(26)
        self._sell_price_up = QLabel(f"涨停 {self._sell_stock['uplimit']:.2f}")
        self._sell_price_up.setObjectName("priceUplimit")
        self._sell_price_down = QLabel(f"跌停 {self._sell_stock.get('downlimit', 0.0):.2f}")
        self._sell_price_down.setObjectName("priceDownlimit")
        self._sell_user_btn = QPushButton("全部")
        self._sell_user_btn.setFixedWidth(70)
        self._sell_user_btn.setObjectName("sellUserBtn")
        self._sell_user_btn.clicked.connect(self._on_sell_user_btn_click)
        hlay.addWidget(self._sell_name_lbl)
        hlay.addWidget(uplimit_btn)
        hlay.addWidget(self._sell_price_up)
        hlay.addWidget(self._sell_price_down)
        hlay.addStretch()
        hlay.addWidget(self._sell_user_btn)

        row1 = QWidget()
        r1lay = QHBoxLayout(row1)
        r1lay.setContentsMargins(0, 0, 0, 0)
        r1lay.setSpacing(8)
        r1lay.addWidget(self._lbl("跟盘价"))
        c1 = QComboBox(); c1.addItems(["买1","买2","买3","买4","买5","买6","买7","买8"]); c1.setFixedWidth(65)
        r1lay.addWidget(c1)
        r1lay.addWidget(self._lbl("限价"))
        self._sell_sb_price = QDoubleSpinBox()
        self._sell_sb_price.setRange(0, 9999)
        self._sell_sb_price.setValue(self._sell_stock["current"])
        self._sell_sb_price.setDecimals(2)
        self._sell_sb_price.setFixedWidth(80)
        r1lay.addWidget(self._sell_sb_price)
        r1lay.addWidget(self._lbl("限仓"))
        c2 = QComboBox(); c2.addItems(["1/1","1/2","1/3","1/4","1/5"]); c2.setFixedWidth(65)
        r1lay.addWidget(c2)
        r1lay.addStretch()

        row2 = QWidget()
        r2lay = QHBoxLayout(row2)
        r2lay.setContentsMargins(0, 0, 0, 0)
        r2lay.setSpacing(8)
        self._strategy_combo = QComboBox()
        self._strategy_combo.setFixedWidth(160)
        self._strategy_combo.currentIndexChanged.connect(self._on_strategy_changed)
        self._sb_vol = QSpinBox()
        self._sb_vol.setRange(0, 999999); self._sb_vol.setValue(2000); self._sb_vol.setFixedWidth(80)
        self._lbl_vol_unit = self._lbl("股")
        self._sb_ms = QSpinBox()
        self._sb_ms.setRange(0, 99999); self._sb_ms.setValue(3000); self._sb_ms.setFixedWidth(80)
        self._lbl_ms_unit = self._lbl("毫秒")
        r2lay.addWidget(self._strategy_combo)
        r2lay.addWidget(self._sb_vol)
        r2lay.addWidget(self._lbl_vol_unit)
        r2lay.addWidget(self._sb_ms)
        r2lay.addWidget(self._lbl_ms_unit)
        r2lay.addStretch()
        self._btn_auto = QPushButton("自动卖")
        self._btn_auto.setObjectName("btnAutoSell")
        self._btn_auto.setFixedWidth(88)
        self._btn_auto.clicked.connect(self._on_auto_sell)

        row3 = QWidget()
        r3lay = QHBoxLayout(row3)
        r3lay.setContentsMargins(0, 0, 0, 0)
        r3lay.setSpacing(8)
        grp = QButtonGroup(row3)
        rb_qty = QRadioButton("按数量"); rb_qty.setChecked(True)
        self._sb_qty = QSpinBox(); self._sb_qty.setRange(1, 9999); self._sb_qty.setValue(1); self._sb_qty.setFixedWidth(60)
        rb_pos = QRadioButton("按仓位")
        self._sb_pos = QSpinBox(); self._sb_pos.setRange(1, 100); self._sb_pos.setValue(1); self._sb_pos.setFixedWidth(60)
        grp.addButton(rb_qty); grp.addButton(rb_pos)
        r3lay.addWidget(rb_qty); r3lay.addWidget(self._sb_qty); r3lay.addWidget(self._lbl("手"))
        r3lay.addWidget(rb_pos); r3lay.addWidget(self._sb_pos); r3lay.addWidget(self._lbl("%"))
        r3lay.addStretch()
        self._rb_qty = rb_qty; self._rb_pos = rb_pos
        self._btn_manual = QPushButton("手动卖")
        self._btn_manual.setObjectName("btnManualSell")
        self._btn_manual.setFixedWidth(88)
        self._btn_manual.clicked.connect(self._on_manual_sell)

        row4 = QWidget()
        r4lay = QHBoxLayout(row4)
        r4lay.setContentsMargins(0, 0, 0, 0)
        r4lay.setSpacing(8)
        r4lay.addWidget(self._lbl("指定价格"))
        _down = self._sell_stock.get("downlimit", 0.0)
        _up   = self._sell_stock.get("uplimit", 9999.0)
        self._sell_sb_fix = QDoubleSpinBox()
        self._sell_sb_fix.setRange(0, 99999)
        self._sell_sb_fix.setValue(_up)
        self._sell_sb_fix.setDecimals(2)
        self._sell_sb_fix.setFixedWidth(90)
        self._sell_sb_fix.setToolTip(f"涨停: {_up:.2f}  |  跌停: {_down:.2f}")
        self._sell_sb_fix.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self._sell_sb_fix.installEventFilter(self)
        r4lay.addWidget(self._sell_sb_fix); r4lay.addStretch()

        btn_col = QWidget()
        bclay = QVBoxLayout(btn_col)
        bclay.setContentsMargins(0, 0, 0, 0); bclay.setSpacing(8)
        bclay.addWidget(self._btn_auto); bclay.addWidget(self._btn_manual); bclay.addStretch()

        form_row = QWidget()
        flayout = QHBoxLayout(form_row)
        flayout.setContentsMargins(0, 0, 0, 0); flayout.setSpacing(0)
        form_inner = QWidget()
        fi_lay = QVBoxLayout(form_inner)
        fi_lay.setContentsMargins(0, 0, 0, 0); fi_lay.setSpacing(4)
        fi_lay.addWidget(row1); fi_lay.addWidget(row2); fi_lay.addWidget(row3); fi_lay.addWidget(row4)
        flayout.addWidget(form_inner, 1); flayout.addWidget(btn_col)

        lay.addWidget(header); lay.addWidget(form_row)

    def _open_settings(self):
        from widgets.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self.window())
        dlg.settings_saved.connect(lambda s: self.refresh_strategies(s.get("strategies", [])))
        dlg.exec()

    def refresh_strategies(self, strategies):
        self._strategies = strategies
        self._strategy_combo.blockSignals(True)
        self._strategy_combo.clear()
        for i, st in enumerate(strategies):
            self._strategy_combo.addItem(f"{i+1}. {st['type']}")
        self._strategy_combo.blockSignals(False)
        if strategies:
            self._on_strategy_changed(0)

    def _refresh_strategies_from_settings(self):
        from widgets.settings_dialog import load_settings
        s = load_settings()
        self.refresh_strategies(s.get("strategies", []))

    def _on_strategy_changed(self, idx):
        if not self._strategies or idx < 0 or idx >= len(self._strategies):
            return
        st = self._strategies[idx]
        stype = st.get("type", "定时定量")
        self._sb_vol.setValue(st.get("param1", 2000))
        self._sb_ms.setValue(st.get("param2", 3000))
        need_ms = stype in ("定时定量", "定时定比例卖出", "封单下降比例")
        self._sb_ms.setVisible(need_ms); self._lbl_ms_unit.setVisible(need_ms)
        if stype == "定时定量":        self._lbl_vol_unit.setText("股")
        elif stype in ("定时定比例卖出", "封单下降比例"): self._lbl_vol_unit.setText("%")
        else:                          self._lbl_vol_unit.setText("手")

    def _check_position_ok(self):
        code = self._current_sell_code
        usr  = self._selected_sell_user
        for row in self._past_hold:
            if row.get("code") != code: continue
            if usr and self._base_name(row.get("usr", "")) != usr: continue
            if row.get("curvol", 0) > 0: return True
        return False

    def _confirm_sell(self, action_desc):
        from widgets.settings_dialog import load_settings
        if not load_settings().get("confirm_sell", True):
            return True
        name = self._sell_name_lbl.text()
        msg = QMessageBox(self)
        msg.setWindowTitle("确认卖出"); msg.setText(f"确认对《{name}》执行{action_desc}？")
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        msg.setDefaultButton(QMessageBox.StandardButton.Ok)
        msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;} QPushButton:default{background:#1565c0;color:white;border:none;} QPushButton:default:hover{background:#0d47a1;}")
        return msg.exec() == QMessageBox.StandardButton.Ok

    def _on_auto_sell(self):
        code = self._current_sell_code
        if not code:
            return
        if self._auto_sell_active:
            # 取消自动卖
            for aid, account in self._auto_sell_accounts.items():
                _send_ctrl({"acc_id": aid, "code": code,
                    "strategy": 2, "sell_type": 1, "open": 0,
                    "stype": self._last_auto_stype})
                _set_status(
                    code=code, status=0, acc_id=aid,
                    account=account, strategy=2,
                    sell_type=1, action_type="cancel_auto_sell",
                    source="sell_panel", stype=self._last_auto_stype
                )
            self._auto_sell_active = False
            self._auto_sell_accounts.clear()
            self._last_auto_stype = ""
            self._btn_auto.setText("自动卖")
            return
        if not self._check_position_ok():
            msg = QMessageBox(self); msg.setWindowTitle("仓位不足")
            msg.setText(f"《{self._sell_name_lbl.text()}》当前仓位为 0，无法卖出。")
            msg.setIcon(QMessageBox.Icon.Warning); msg.setStandardButtons(QMessageBox.StandardButton.Ok)
            msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;}"); msg.exec(); return
        if not self._confirm_sell("自动卖"):
            return
        idx = self._strategy_combo.currentIndex()
        st = self._strategies[idx] if 0 <= idx < len(self._strategies) else {}
        sent = False
        accounts = {}
        for row in self._past_hold:
            if row.get("code") != code: continue
            if row.get("curvol", 0) <= 0: continue
            if self._selected_sell_user and self._base_name(row.get("usr", "")) != self._selected_sell_user:
                continue
            aid = row.get("acc_id")
            if aid is not None:
                account = self._base_name(row.get("usr", ""))
                _send_ctrl({"acc_id": aid, "code": code,
                    "strategy": 2, "sell_type": 2, "open": 1, "stype": st.get("type",""),
                    **self._build_params(st.get("type",""))})
                _set_status(
                    code=code,
                    status="pending", acc_id=aid,
                    account=account, strategy=2,
                    sell_type=2, action_type="auto_sell",
                    source="sell_panel", stype=st.get("type","")
                )
                accounts[aid] = account
                sent = True
        if sent:
            self._auto_sell_active = True
            self._auto_sell_accounts = accounts
            self._last_auto_stype = st.get("type", "")
            self._btn_auto.setText("关闭卖出")
            self._btn_auto.setProperty("closing", "true")
            self._btn_auto.style().unpolish(self._btn_auto)
            self._btn_auto.style().polish(self._btn_auto)

    def _on_manual_sell(self):
        code = self._current_sell_code
        if not code:
            return
        if self._manual_sell_active:
            # 取消手动卖
            for aid, account in self._manual_sell_accounts.items():
                _send_ctrl({"acc_id": aid, "code": code,
                    "strategy": 2, "sell_type": 1, "open": 0,
                    "manual": 1, "stype": self._last_manual_stype})
                _set_status(
                    code=code, status=0, acc_id=aid,
                    account=account, strategy=2,
                    sell_type=1, action_type="cancel_manual_sell",
                    source="sell_panel", stype=self._last_manual_stype
                )
            self._manual_sell_active = False
            self._manual_sell_accounts.clear()
            self._last_manual_stype = ""
            self._btn_manual.setText("手动卖")
            return
        if not self._check_position_ok():
            msg = QMessageBox(self); msg.setWindowTitle("仓位不足")
            msg.setText(f"《{self._sell_name_lbl.text()}》当前仓位为 0，无法卖出。")
            msg.setIcon(QMessageBox.Icon.Warning); msg.setStandardButtons(QMessageBox.StandardButton.Ok)
            msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;}"); msg.exec(); return
        if not self._confirm_sell("手动卖"):
            return
        idx = self._strategy_combo.currentIndex()
        st = self._strategies[idx] if 0 <= idx < len(self._strategies) else {}
        sent = False
        accounts = {}
        for row in self._past_hold:
            if row.get("code") != code: continue
            if row.get("curvol", 0) <= 0: continue
            if self._selected_sell_user and self._base_name(row.get("usr", "")) != self._selected_sell_user:
                continue
            aid = row.get("acc_id")
            if aid is not None:
                account = self._base_name(row.get("usr", ""))
                _send_ctrl({"acc_id": aid, "code": code,
                    "strategy": 2, "sell_type": 2, "open": 1, "manual": 1, "stype": st.get("type",""),
                    **self._build_params(st.get("type","")),
                    "qty": self._sb_qty.value() if self._rb_qty.isChecked() else 0,
                    "pos_pct": self._sb_pos.value() if self._rb_pos.isChecked() else 0})
                _set_status(
                    code=code,
                    status="pending", acc_id=aid,
                    account=account, strategy=2,
                    sell_type=2, action_type="manual_sell",
                    source="sell_panel", stype=st.get("type","")
                )
                accounts[aid] = account
                sent = True
        if sent:
            self._manual_sell_active = True
            self._manual_sell_accounts = accounts
            self._last_manual_stype = st.get("type", "")
            self._btn_manual.setText("关闭卖出")
            self._btn_manual.setProperty("closing", "true")
            self._btn_manual.style().unpolish(self._btn_manual)
            self._btn_manual.style().polish(self._btn_manual)

    def update_stock(self, name, code, uplimit, downlimit, current):
        if code != self._current_sell_code:
            self._current_sell_code  = code
            self._selected_sell_user = None
            self._sell_user_btn.setText("全部")
            self._reset_sell_buttons()
        self._sell_name_lbl.setText(f"{name}  {code}")
        self._sell_price_up.setText(f"涨停 {uplimit:.2f}")
        self._sell_price_down.setText(f"跌停 {downlimit:.2f}")
        self._sell_sb_price.setValue(current)
        self._uplimit = uplimit
        self._downlimit = downlimit
        self._sell_sb_fix.setRange(0, 99999)
        self._sell_sb_fix.setToolTip(f"涨停: {uplimit:.2f}  |  跌停: {downlimit:.2f}")
        self._sell_sb_fix.setValue(uplimit)

    def _reset_sell_buttons(self):
        self._auto_sell_active = False
        self._manual_sell_active = False
        self._auto_sell_accounts.clear()
        self._manual_sell_accounts.clear()
        self._last_auto_stype = ""
        self._last_manual_stype = ""
        self._btn_auto.setText("自动卖")
        self._btn_auto.setProperty("closing", "false")
        self._btn_auto.style().unpolish(self._btn_auto)
        self._btn_auto.style().polish(self._btn_auto)
        self._btn_manual.setText("手动卖")
        self._btn_manual.setProperty("closing", "false")
        self._btn_manual.style().unpolish(self._btn_manual)
        self._btn_manual.style().polish(self._btn_manual)

    def set_past_hold(self, past_hold):
        self._past_hold = past_hold

    def _on_sell_user_btn_click(self):
        base_names = []
        seen = set()
        for row in self._past_hold:
            if row.get("code") == self._current_sell_code:
                base = self._base_name(row.get("usr", ""))
                if base and base not in seen:
                    seen.add(base); base_names.append(base)
        menu = QMenu(self)
        menu.setStyleSheet("QMenu{background:#1e3a5f;color:#e0e8f0;border:1px solid #2a4060;}"
                           "QMenu::item:selected{background:#2a5080;}QMenu::item{padding:4px 20px;}")
        menu.addAction("全部").triggered.connect(lambda: self._select_sell_user(None))
        if base_names:
            menu.addSeparator()
            for base in base_names:
                menu.addAction(base).triggered.connect(lambda checked, u=base: self._select_sell_user(u))
        menu.exec(self._sell_user_btn.mapToGlobal(self._sell_user_btn.rect().bottomLeft()))

    def _select_sell_user(self, usr):
        self._selected_sell_user = usr
        self._sell_user_btn.setText("全部" if usr is None else usr)

    def _param_keys(self, stype):
        if stype == '定时定量':
            return 'each_vol', 'interval_ms'
        elif stype in ('定时定比例卖出', '封单下降比例'):
            return 'ratio', 'interval_ms'
        elif stype == '低买一量':
            return 'b1vol', None
        elif stype == '委卖跟单':
            return 'sellvol', None
        return 'param1', 'param2'

    def _build_params(self, stype):
        k1, k2 = self._param_keys(stype)
        params = {k1: self._sb_vol.value()}
        if k2 and self._sb_ms.isVisible():
            params[k2] = self._sb_ms.value()
        return params

    def _lbl(self, text):
        lbl = QLabel(text)
        lbl.setStyleSheet("color:#8aa0b8;font-size:12px;")
        return lbl

    def eventFilter(self, obj, event):
        if obj is self._sell_sb_fix and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                val = self._sell_sb_fix.value()
                if val > self._uplimit:
                    self._sell_sb_fix.setValue(self._uplimit)
                elif val < self._downlimit:
                    self._sell_sb_fix.setValue(self._downlimit)
        return super().eventFilter(obj, event)

    @staticmethod
    def _base_name(usr):
        idx = usr.find('（')  # full-width (
        if idx == -1:
            idx = usr.find('(')
        return usr[:idx].strip() if idx != -1 else usr
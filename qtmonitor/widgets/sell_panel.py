from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QComboBox, QDoubleSpinBox, QSpinBox,
                             QRadioButton, QAbstractSpinBox, QMenu, QMessageBox,
                             QButtonGroup, QLineEdit, QApplication, QDialog,
                             QPlainTextEdit)
from PyQt6.QtCore import Qt, QEvent
from data.ctrl import send as _send_ctrl, set_status as _set_status, get_status as _get_status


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
        self._stock_state_cache = {}
        # 全局事件过滤器：点击任意位置时，如果焦点在价格输入框上则自动校验
        QApplication.instance().installEventFilter(self)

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
        self._follow_combo = QComboBox(); self._follow_combo.addItems(["买1","买2","买3","买4","买5","买6","买7","买8"]); self._follow_combo.setFixedWidth(65)
        r1lay.addWidget(self._follow_combo)
        r1lay.addWidget(self._lbl("限价"))
        self._sell_sb_price = QDoubleSpinBox()
        self._sell_sb_price.setRange(0, 9999)
        self._sell_sb_price.setValue(self._sell_stock["current"])
        self._sell_sb_price.setDecimals(2)
        self._sell_sb_price.setFixedWidth(80)
        self._sell_sb_price.setToolTip(f"涨停: {self._sell_stock.get('uplimit', 0.0):.2f}  |  跌停: {self._sell_stock.get('downlimit', 0.0):.2f}")
        self._sell_sb_price.installEventFilter(self)
        le_price = self._sell_sb_price.findChild(QLineEdit)
        if le_price:
            le_price.editingFinished.connect(
                lambda: self._clamp_price(self._sell_sb_price))
        r1lay.addWidget(self._sell_sb_price)
        r1lay.addWidget(self._lbl("限仓"))
        self._sell_limit = QComboBox(); self._sell_limit.addItems(["1/1","1/2","1/3","1/4","1/5"]); self._sell_limit.setFixedWidth(65)
        r1lay.addWidget(self._sell_limit)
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
        le_fix = self._sell_sb_fix.findChild(QLineEdit)
        if le_fix:
            le_fix.editingFinished.connect(
                lambda: self._clamp_price(self._sell_sb_fix))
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
        self._auto_sell_hint = QLabel("")
        self._auto_sell_hint.setObjectName("autoSellHint")
        self._auto_sell_hint.setWordWrap(True)
        self._auto_sell_hint.setVisible(False)
        fi_lay.addWidget(row1); fi_lay.addWidget(row2); fi_lay.addWidget(self._auto_sell_hint); fi_lay.addWidget(row3); fi_lay.addWidget(row4)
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
        elif stype == "低买一量":      self._lbl_vol_unit.setText("万股")
        else:                          self._lbl_vol_unit.setText("手")

    def _check_position_ok(self):
        code = self._current_sell_code
        usr  = self._selected_sell_user
        for row in self._past_hold:
            if row.get("code") != code: continue
            if usr and self._base_name(row.get("usr", "")) != usr: continue
            if row.get("curvol", 0) > 0: return True
        return False

    def _get_target_accounts(self, code):
        """返回当前选中用户范围内、指定股票的可卖账户 {acc_id: account_name}。"""
        accounts = {}
        for row in self._past_hold:
            if row.get("code") != code:
                continue
            if row.get("curvol", 0) <= 0:
                continue
            if self._selected_sell_user and self._base_name(row.get("usr", "")) != self._selected_sell_user:
                continue
            aid = row.get("acc_id")
            if aid is not None:
                accounts[aid] = self._base_name(row.get("usr", ""))
        return accounts

    def _read_redis_active_accounts(self, code):
        """只从 Redis 读取当前股票正在自动卖的账户 ID 集合。"""
        active = set()
        try:
            status_info = _get_status(code, op_type="Manual_Sell")
            if not status_info:
                return active
            accounts = status_info.get('accounts', {})
            if not accounts:
                return active
            name_to_id = {}
            for row in self._past_hold:
                if row.get("code") == code:
                    aid = row.get("acc_id")
                    name = self._base_name(row.get("usr", ""))
                    if aid is not None:
                        name_to_id[name] = aid
                        name_to_id[str(aid)] = aid
            for acc, st in accounts.items():
                if st not in (0, '0', False, None, 'off', 'closed'):
                    aid = name_to_id.get(acc)
                    if aid is not None:
                        active.add(aid)
        except Exception as e:
            print(f'[warn] read redis active auto sell accounts failed: {e}')
        return active

    def _get_active_auto_sell_accounts(self, code):
        """返回当前股票正在自动卖的账户 ID 集合（本地缓存 + Redis）。"""
        active = set(self._auto_sell_accounts.keys())
        active.update(self._read_redis_active_accounts(code))
        return active

    def _update_auto_sell_hint(self):
        """更新自动卖提示条：显示当前正在执行自动卖的账户。"""
        code = self._current_sell_code
        if not code:
            self._auto_sell_hint.setVisible(False)
            return
        active = self._get_active_auto_sell_accounts(code)
        if not active:
            self._auto_sell_hint.setVisible(False)
            return
        names = []
        for aid in sorted(active):
            name = self._auto_sell_accounts.get(aid)
            if not name:
                for row in self._past_hold:
                    if row.get("code") == code and row.get("acc_id") == aid:
                        name = self._base_name(row.get("usr", ""))
                        break
            if name:
                names.append(name)
        if names:
            self._auto_sell_hint.setText(f"当前以下账户正在执行自动卖：{'、'.join(names)}")
            self._auto_sell_hint.setVisible(True)
        else:
            self._auto_sell_hint.setVisible(False)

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
        idx = self._strategy_combo.currentIndex()
        sell_type = idx + 1 if 0 <= idx < len(self._strategies) else 1

        target_accounts = self._get_target_accounts(code)
        if not target_accounts:
            msg = QMessageBox(self); msg.setWindowTitle("仓位不足")
            msg.setText(f"《{self._sell_name_lbl.text()}》当前选中账户无可卖仓位。")
            msg.setIcon(QMessageBox.Icon.Warning); msg.setStandardButtons(QMessageBox.StandardButton.Ok)
            msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;}"); msg.exec(); return

        active_accounts = self._get_active_auto_sell_accounts(code)
        selected_active = {aid: name for aid, name in target_accounts.items() if aid in active_accounts}

        # 当前选中账户全部已在运行 -> 停止
        if len(selected_active) == len(target_accounts):
            for aid, account in selected_active.items():
                _send_ctrl({"account_id": aid, "code": code,
                    "strategy": 2, "type": sell_type, "auto": 0, "open": 0})
                _set_status(
                    code=code, status=0, acc_id=aid,
                    account=account, strategy="Manual_Sell",
                    sell_type=sell_type, action_type="cancel_auto_sell",
                    source="sell_panel", stype=self._last_auto_stype
                )
                self._auto_sell_accounts.pop(aid, None)
            if not self._auto_sell_accounts:
                self._auto_sell_active = False
                self._last_auto_stype = ""
            self._apply_button_state()
            self._update_auto_sell_hint()
            self._save_current_state()
            return

        # 启动自动卖：跳过已运行账户
        already_running = {aid: name for aid, name in target_accounts.items() if aid in active_accounts}
        not_running = {aid: name for aid, name in target_accounts.items() if aid not in active_accounts}

        if not not_running:
            names = "、".join(already_running.values())
            self._warn_white("自动卖", f"账户{names}当前正在执行自动卖，无需重复启动")
            return

        st = self._strategies[idx] if 0 <= idx < len(self._strategies) else {}
        stype = st.get("type", "")
        if already_running:
            run_names = "、".join(already_running.values())
            new_names = "、".join(not_running.values())
            desc = f"自动卖（将为{new_names}启动，{run_names}已在运行将跳过）"
        else:
            desc = "自动卖"
        if not self._confirm_sell(desc):
            return

        sent = False
        accounts = {}
        for aid, account in not_running.items():
            row = None
            for r in self._past_hold:
                if r.get("code") == code and r.get("acc_id") == aid:
                    row = r
                    break
            if not row:
                continue
            total_sell_vol = self._calc_total_sell_vol(row)
            price_fen = int(self._sell_sb_price.value() * 100)
            follow = self._follow_combo.currentIndex() + 1
            _send_ctrl({"account_id": aid, "code": code,
                "strategy": 2, "type": sell_type, "auto": 0, "open": 1,
                "follow": follow,
                "price": price_fen,
                "vol": total_sell_vol,
                **self._build_params(stype)})
            _set_status(
                code=code,
                status=1, acc_id=aid,
                account=account, strategy="Manual_Sell",
                sell_type=sell_type, action_type="auto_sell",
                source="sell_panel", stype=stype
            )
            accounts[aid] = account
            sent = True
        if sent:
            self._auto_sell_active = True
            self._auto_sell_accounts.update(accounts)
            self._last_auto_stype = stype
            self._apply_button_state()
            self._update_auto_sell_hint()
            self._save_current_state()

    def _on_manual_sell(self):
        code = self._current_sell_code
        if not code:
            return
        if not self._check_position_ok():
            msg = QMessageBox(self); msg.setWindowTitle("仓位不足")
            msg.setText(f"《{self._sell_name_lbl.text()}》当前仓位为 0，无法卖出。")
            msg.setIcon(QMessageBox.Icon.Warning); msg.setStandardButtons(QMessageBox.StandardButton.Ok)
            msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;}"); msg.exec(); return

        from widgets.settings_dialog import load_settings
        if not load_settings().get("confirm_sell", True):
            self._execute_manual_sell()
            return

        name = self._sell_stock.get("name", "")
        price = self._sell_sb_fix.value()
        accounts = []
        for row in self._past_hold:
            if row.get("code") != code: continue
            if row.get("curvol", 0) <= 0: continue
            if self._selected_sell_user and self._base_name(row.get("usr", "")) != self._selected_sell_user:
                continue
            aid = row.get("acc_id")
            if aid is not None:
                account = self._base_name(row.get("usr", ""))
                accounts.append(account)

        if not accounts:
            return

        if self._rb_qty.isChecked():
            vol_str = f"{self._sb_qty.value()}手"
        else:
            vol_str = "按仓位比例"

        # 账号信息：单账号直接显示，多账号用顿号连接
        if len(accounts) == 1:
            account_str = accounts[0]
        else:
            account_str = "、".join(accounts)

        msg = QMessageBox(self)
        msg.setWindowTitle("手动卖出")
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setText(
            f"账号：{account_str}\n"
            f"股票：{name}\n"
            f"方向：卖出\n"
            f"价格：{price:.2f}\n"
            f"数量：{vol_str}"
        )
        msg.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        msg.setDefaultButton(QMessageBox.StandardButton.Ok)
        msg.setStyleSheet(
            "QMessageBox{background-color:white;}"
            "QLabel{color:#333;font-size:13px;}"
            "QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;}"
            "QPushButton:hover{background:#e0e0e0;}"
            "QPushButton:default{background:#1565c0;color:white;border:none;}"
            "QPushButton:default:hover{background:#0d47a1;}"
        )
        if msg.exec() == QMessageBox.StandardButton.Ok:
            self._execute_manual_sell()

    def _execute_manual_sell(self):
        code = self._current_sell_code
        if not code:
            return
        price_fen = int(self._sell_sb_fix.value() * 100)
        for row in self._past_hold:
            if row.get("code") != code: continue
            if row.get("curvol", 0) <= 0: continue
            if self._selected_sell_user and self._base_name(row.get("usr", "")) != self._selected_sell_user:
                continue
            aid = row.get("acc_id")
            if aid is not None:
                if self._rb_qty.isChecked():
                    vol = self._sb_qty.value() * 100
                else:
                    vol = int(row.get("curvol", 0) * self._sb_pos.value() / 100)
                _send_ctrl({
                    "account_id": aid,
                    "code": code,
                    "strategy": 2,
                    "type": 0,
                    "auto": 0,
                    "open": 1,
                    "price": price_fen,
                    "vol": vol
                })
        # 手动卖为一次性操作，不返回状态到 op，按钮保持"手动卖"

    def update_stock(self, name, code, uplimit, downlimit, current):
        # 同步 _sell_stock，否则手动卖确认弹窗等处读到的还是初始占位值（显示“无”）
        self._sell_stock.update({'name': name, 'code': code, 'uplimit': uplimit,
                                 'downlimit': downlimit, 'current': current})
        if code != self._current_sell_code:
            self._save_current_state()
            self._current_sell_code  = code
            self._selected_sell_user = None
            self._sell_user_btn.setText("全部")
            self._restore_state_for_code(code)
        self._sell_name_lbl.setText(f"{name}  {code}")
        self._sell_price_up.setText(f"涨停 {uplimit:.2f}")
        self._sell_price_down.setText(f"跌停 {downlimit:.2f}")
        self._sell_sb_price.setValue(current)
        self._uplimit = uplimit
        self._downlimit = downlimit
        self._sell_sb_fix.setRange(0, 99999)
        self._sell_sb_fix.setToolTip(f"涨停: {uplimit:.2f}  |  跌停: {downlimit:.2f}")
        self._sell_sb_price.setToolTip(f"涨停: {uplimit:.2f}  |  跌停: {downlimit:.2f}")
        self._sell_sb_fix.setValue(uplimit)
        self._update_auto_sell_hint()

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
        if hasattr(self, "_auto_sell_hint"):
            self._auto_sell_hint.setVisible(False)

    def _save_current_state(self):
        code = self._current_sell_code
        if not code:
            return
        self._stock_state_cache[code] = {
            'auto_active': self._auto_sell_active,
            'manual_active': self._manual_sell_active,
            'auto_accounts': dict(self._auto_sell_accounts),
            'manual_accounts': dict(self._manual_sell_accounts),
            'last_auto_stype': self._last_auto_stype,
            'last_manual_stype': self._last_manual_stype,
        }

    def _restore_state_for_code(self, code):
        state = self._stock_state_cache.get(code)
        if state:
            self._auto_sell_active = state['auto_active']
            self._manual_sell_active = state['manual_active']
            self._auto_sell_accounts = dict(state['auto_accounts'])
            self._manual_sell_accounts = dict(state['manual_accounts'])
            self._last_auto_stype = state['last_auto_stype']
            self._last_manual_stype = state['last_manual_stype']
            self._apply_button_state()
        else:
            self._reset_sell_buttons()
        self._sync_from_redis(code)

    def _sync_from_redis(self, code):
        try:
            active = self._read_redis_active_accounts(code)
            # 用 Redis 状态覆盖本地缓存
            self._auto_sell_accounts = {}
            for aid in active:
                name = None
                for row in self._past_hold:
                    if row.get("code") == code and row.get("acc_id") == aid:
                        name = self._base_name(row.get("usr", ""))
                        break
                self._auto_sell_accounts[aid] = name or f"账号{aid}"
            self._auto_sell_active = bool(self._auto_sell_accounts)
            self._apply_button_state()
            self._update_auto_sell_hint()
        except Exception as e:
            print(f'[warn] sync sell state from redis failed: {e}')

    def _apply_button_state(self):
        code = self._current_sell_code
        target_accounts = self._get_target_accounts(code) if code else {}
        active_accounts = self._get_active_auto_sell_accounts(code) if code else set()
        all_active = target_accounts and all(aid in active_accounts for aid in target_accounts)
        self._btn_auto.setText("停止" if all_active else "自动卖")
        self._btn_auto.setProperty("closing", "true" if all_active else "false")
        self._btn_auto.style().unpolish(self._btn_auto)
        self._btn_auto.style().polish(self._btn_auto)

        self._btn_manual.setText("手动卖")
        self._btn_manual.setProperty("closing", "false")
        self._btn_manual.style().unpolish(self._btn_manual)
        self._btn_manual.style().polish(self._btn_manual)

    def daily_reset(self):
        self._auto_sell_active = False
        self._manual_sell_active = False
        self._auto_sell_accounts.clear()
        self._manual_sell_accounts.clear()
        self._last_auto_stype = ""
        self._last_manual_stype = ""
        self._stock_state_cache.clear()
        self._reset_sell_buttons()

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
        self._apply_button_state()
        self._update_auto_sell_hint()

    @staticmethod
    def _warn_white(parent, title, text):
        msg = QMessageBox(parent)
        msg.setWindowTitle(title); msg.setText(text)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;}")
        msg.exec()

    def _calc_total_sell_vol(self, row):
        """根据限仓比例和可卖数量计算总卖出量；1/1时不取整直接全卖，其他情况向上取整到整百；68开头股票有特殊规则"""
        sellable = int(row.get('sellable', 0))
        if sellable <= 0:
            return 0
        limit_idx = self._sell_limit.currentIndex()
        # 1/1 全部卖：直接返回可卖数量，不做取整
        if limit_idx == 0:
            return sellable
        ratio = 1.0 / (limit_idx + 1)
        vol = sellable * ratio
        # 向上取整到整百
        vol = int((vol + 99) // 100 * 100)
        # 68开头股票特殊规则
        code = str(row.get('code', ''))
        if code.startswith('68'):
            if sellable < 200:
                vol = sellable
            elif vol < 200:
                vol = 200
        return int(vol)

    def _param_keys(self, stype):
        if stype == '定时定量':
            return 'each_vol', 'interval_ms'
        elif stype == '定时定比例卖出':
            return 'ratio', 'interval_ms'
        elif stype == '封单下降比例':
            return 'ratio', 'interval_ms'
        elif stype in ('低买一量', '委卖跟单'):
            return None, None
        return 'param1', 'param2'

    def _build_params(self, stype):
        k1, k2 = self._param_keys(stype)
        val = self._sb_vol.value()
        params = {}
        if k1:
            # 低买一量单位是"万股"，转成股
            if stype == '低买一量':
                val = val * 10000
            params[k1] = val
        if k2 and self._sb_ms.isVisible():
            params[k2] = self._sb_ms.value()
        return params

    def _lbl(self, text):
        lbl = QLabel(text)
        lbl.setStyleSheet("color:#8aa0b8;font-size:12px;")
        return lbl

    def _clamp_price(self, spinbox):
        """校验 spinbox 的值，超过涨停或低于跌停时自动修正"""
        val = spinbox.value()
        if val > self._uplimit:
            spinbox.setValue(self._uplimit)
        elif val < self._downlimit:
            spinbox.setValue(self._downlimit)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if obj is self._sell_sb_fix:
                    self._clamp_price(self._sell_sb_fix)
                elif obj is self._sell_sb_price:
                    self._clamp_price(self._sell_sb_price)
        elif event.type() == QEvent.Type.MouseButtonPress:
            fw = QApplication.focusWidget()
            if fw and isinstance(fw, QLineEdit):
                parent_spin = fw.parent()
                if parent_spin in (self._sell_sb_price, self._sell_sb_fix):
                    # 点击的不是该 lineEdit 或其父 spinbox 本身
                    if obj is not fw and obj is not parent_spin:
                        self._clamp_price(parent_spin)
        return super().eventFilter(obj, event)

    @staticmethod
    def _base_name(usr):
        idx = usr.find('（')  # full-width (
        if idx == -1:
            idx = usr.find('(')
        return usr[:idx].strip() if idx != -1 else usr
class ManualSellConfirmDialog(QDialog):
    """手动卖出确认弹窗，汇总显示所有账号"""

    def __init__(self, parent, accounts, name, price, vol):
        super().__init__(parent)
        self.setWindowTitle("手动卖出")
        self.setMinimumSize(420, 360)
        self.resize(460, 400)
        self._confirmed = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        # 信息区域
        info = QLabel(f"股票：{name}\n方向：卖出\n价格：{price}")
        info.setStyleSheet("color:#333;font-size:14px;line-height:1.6;")
        lay.addWidget(info)

        # 账号标签
        acc_lbl = QLabel("账号：")
        acc_lbl.setStyleSheet("color:#333;font-size:14px;font-weight:bold;")
        lay.addWidget(acc_lbl)

        # 账号列表（只读文本框，可完整显示所有账号）
        self._acc_edit = QPlainTextEdit("\n".join(accounts))
        self._acc_edit.setReadOnly(True)
        self._acc_edit.setStyleSheet(
            "QPlainTextEdit{background:#f7f8fa;border:1px solid #ddd;border-radius:4px;"
            "color:#333;font-size:13px;padding:6px;}"
        )
        lay.addWidget(self._acc_edit)

        # 数量
        vol_text = f"{vol}手" if vol is not None else "按仓位比例"
        vol_lbl = QLabel(f"数量：{vol_text}")
        vol_lbl.setStyleSheet("color:#333;font-size:14px;")
        lay.addWidget(vol_lbl)

        lay.addStretch()

        # 按钮区域
        btn_lay = QHBoxLayout()
        btn_lay.addStretch()

        btn_cancel = QPushButton("取消")
        btn_cancel.setFixedWidth(80)
        btn_cancel.setStyleSheet(
            "QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:4px;"
            "padding:6px 16px;font-size:13px;}"
            "QPushButton:hover{background:#e0e0e0;}"
        )
        btn_cancel.clicked.connect(self.reject)

        btn_ok = QPushButton("确定")
        btn_ok.setFixedWidth(80)
        btn_ok.setStyleSheet(
            "QPushButton{background:#1565c0;color:white;border:none;border-radius:4px;"
            "padding:6px 16px;font-size:13px;}"
            "QPushButton:hover{background:#0d47a1;}"
        )
        btn_ok.clicked.connect(self.accept)
        btn_ok.setDefault(True)

        btn_lay.addWidget(btn_cancel)
        btn_lay.addWidget(btn_ok)
        lay.addLayout(btn_lay)

    def exec(self):
        super().exec()
        return self.result() == QDialog.DialogCode.Accepted


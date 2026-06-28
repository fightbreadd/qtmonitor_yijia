from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QTableWidget, QTableWidgetItem,
                             QAbstractItemView, QHeaderView, QFrame,
                             QSplitter, QComboBox, QDoubleSpinBox, QSpinBox,
                             QRadioButton, QButtonGroup, QCheckBox, QSizePolicy,
                             QMenu, QAbstractSpinBox, QMessageBox)
from PyQt6.QtCore import Qt, QSize, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from widgets.state_badge import StateBadge
from data.ctrl import send as _send_ctrl, set_status as _set_status
from widgets.sell_panel import SellPanel


class RightPanel(QWidget):
    _ws_refresh = pyqtSignal(dict)

    def __init__(self, trade_hold, past_hold, usr_asset, buy_ordin, sell_ordin, sell_stock, parent=None, ws_client=None):
        super().__init__(parent)
        self.setObjectName("rightPanel")
        self.trade_hold = trade_hold
        self.past_hold  = past_hold
        self.usr_asset  = usr_asset
        self.buy_ordin  = buy_ordin
        self.sell_ordin = sell_ordin
        self.sell_stock = sell_stock
        self.ws_client  = ws_client
        self._active_top = "hold_today"
        self._today_sort_key = None
        self._today_sort_asc = True
        self._past_sort_key = None
        self._past_sort_asc = True
        self._sell_toggle_states = {}
        self._cancelled_order_ids = set()  # local_id已发撤单，刷新时保留状态
        self._ws_refresh.connect(self._on_ws_refresh)
        self._build()
        self._start_db_refresh()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setHandleWidth(2)
        splitter.addWidget(self._build_top())
        splitter.addWidget(self._build_bottom())
        splitter.setSizes([480, 420])
        root.addWidget(splitter)

    def _build_top(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        tab_bar = QWidget(); tab_bar.setObjectName("titleBar")
        tlay = QHBoxLayout(tab_bar); tlay.setContentsMargins(0, 0, 0, 0); tlay.setSpacing(0)
        tabs = [("hold_today","今持仓",False),("hold_past","昨持仓",True),
                ("asset","账号信息",False),("buy_record","买委托列表",True)]
        self._top_btns = {}
        for key, label, has_check in tabs:
            btn = QPushButton(label); btn.setObjectName("tabBtn")
            btn.setProperty("active", "true" if key == self._active_top else "false")
            btn.setFixedHeight(38)
            btn.clicked.connect(lambda _, k=key: self._switch_top(k))
            self._top_btns[key] = btn; tlay.addWidget(btn)
            if has_check:
                cb = QCheckBox(); cb.setChecked(True)
                cb.setStyleSheet("margin-left:2px;margin-right:6px;"); tlay.addWidget(cb)
                if key == "hold_past":   self._cb_past_hold = cb; cb.toggled.connect(self._filter_past_hold)
                if key == "buy_record":  self._cb_buy_record = cb; cb.toggled.connect(self._filter_buy_record)
        tlay.addStretch()
        self.page_hold_today = self._build_hold_table(self.trade_hold, show_op=False)
        self.page_hold_past  = self._build_hold_table(self.past_hold,  show_op=True)
        self._filter_past_hold(True)
        self.page_hold_past.cellClicked.connect(self._on_past_hold_click)
        hdr_past = self.page_hold_past.horizontalHeader(); hdr_past.setSectionsClickable(True)
        hdr_past.sectionClicked.connect(self._on_past_hold_header_click)
        hdr_today = self.page_hold_today.horizontalHeader(); hdr_today.setSectionsClickable(True)
        hdr_today.sectionClicked.connect(self._on_today_hold_header_click)
        self.page_asset      = self._build_asset_table()
        self.page_buy_record = self._build_order_table(self.buy_ordin, show_traded=False)
        self._filter_buy_record(True)
        for page, key in [(self.page_hold_today,"hold_today"),(self.page_hold_past,"hold_past"),
                          (self.page_asset,"asset"),(self.page_buy_record,"buy_record")]:
            page.setVisible(key == self._active_top)
        lay.addWidget(tab_bar)
        for page in [self.page_hold_today, self.page_hold_past, self.page_asset, self.page_buy_record]:
            lay.addWidget(page, 1)
        return w

    def _switch_top(self, key):
        self._active_top = key
        pages = {"hold_today": self.page_hold_today, "hold_past": self.page_hold_past,
                 "asset": self.page_asset, "buy_record": self.page_buy_record}
        for k, btn in self._top_btns.items():
            active = (k == key)
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn); btn.style().polish(btn)
            pages[k].setVisible(active)

    def _make_table(self, headers):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(26)
        t.horizontalHeader().setStretchLastSection(True)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        t.horizontalHeader().setMinimumSectionSize(60)
        return t

    def _add_item(self, table, row, col, text, color=None, align=Qt.AlignmentFlag.AlignCenter):
        item = QTableWidgetItem(str(text))
        item.setTextAlignment(align)
        item.setForeground(QColor(color if color else "#ccd9e8"))
        table.setItem(row, col, item)

    def _build_hold_table(self, data, show_op):
        headers = ["帐号","股票名称","可卖数量","持仓数量","市值(万)","持仓成本","盈亏"]
        if show_op: headers.append("操作")
        t = self._make_table(headers)
        for row_data in data:
            r = t.rowCount(); t.insertRow(r)
            self._add_item(t, r, 0, row_data["usr"])
            t.item(r, 0).setData(Qt.ItemDataRole.UserRole, row_data)
            self._add_item(t, r, 1, row_data["codename"])
            self._add_item(t, r, 2, str(row_data["sellable"]))
            self._add_item(t, r, 3, str(row_data["curvol"]))
            self._add_item(t, r, 4, f'{row_data["value"]/10000:,.2f}')
            self._add_item(t, r, 5, f'{row_data["cost"]:.2f}')
            profit = row_data["profit"]
            pc = "#f44336" if profit > 0 else ("#4caf50" if profit < 0 else "#e0e8f0")
            self._add_item(t, r, 6, f'{profit:,.2f}', color=pc)
            if show_op:
                _acc = row_data.get("acc_id"); _cod = row_data.get("code","")
                _lbl = self._sell_toggle_states.get((_acc, _cod),
                       "关闭卖出" if not row_data.get("off") else "启动卖出")
                op_btn = QPushButton(_lbl)
                op_btn.setObjectName("btnCloseSell" if _lbl == "关闭卖出" else "btnStartSell")
                op_btn.setFixedHeight(24)
                op_btn.style().polish(op_btn)
                self._bind_sell_toggle(op_btn, _acc, _cod, row_data)
                t.setCellWidget(r, 7, self._wrap_widget(op_btn))
        t.setColumnWidth(4, 78)
        t.resizeColumnToContents(0)
        return t

    @staticmethod
    def _base_name(name):
        text = str(name or "")
        for sep in (chr(0xff08), '('):
            if sep in text:
                return text.split(sep, 1)[0].strip()
        return text.strip()

    @staticmethod
    def _asset_sort_key(row):
        name = row.get("usr", "")
        idx = name.find('（')
        if idx == -1:
            idx = name.find('(')
        return name[:idx].strip() if idx != -1 else name

    def _build_asset_table(self):
        headers = ["账号名称","总资产（万）","可用资金（万）"]
        t = self._make_table(headers)
        for row_data in sorted(self.usr_asset, key=self._asset_sort_key):
            r = t.rowCount(); t.insertRow(r)
            self._add_item(t, r, 0, row_data["usr"])
            self._add_item(t, r, 1, str(row_data["avail_fund"]))
            self._add_item(t, r, 2, str(row_data["avail_asset"]))
        hdr = t.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setStretchLastSection(False)
        t.resizeColumnToContents(0)
        return t

    def _build_order_table(self, data, show_traded=True):
        if show_traded:
            headers = ["帐号","股票名称","数量","已成交数量","状态","价格","报单编号","操作"]
        else:
            headers = ["帐号","股票名称","未成交数量","报单时间","状态","价格","报单编号","操作"]
        t = self._make_table(headers)
        for row_data in data:
            r = t.rowCount(); t.insertRow(r)
            self._add_item(t, r, 0, row_data["usr"])
            t.item(r, 0).setData(Qt.ItemDataRole.UserRole, row_data.get("cancelable", False))
            self._add_item(t, r, 1, row_data["codename"])
            if show_traded:
                self._add_item(t, r, 2, str(row_data["notradevol"]))
                self._add_item(t, r, 3, str(row_data.get("total_vol", 0)))
            else:
                self._add_item(t, r, 2, str(row_data["notradevol"]))
                self._add_item(t, r, 3, row_data.get("order_time",""))
            badge = StateBadge(row_data["state"])
            t.setCellWidget(r, 4, self._wrap_widget(badge))
            self._add_item(t, r, 5, f'{row_data["price"]:.2f}')
            self._add_item(t, r, 6, str(row_data["local_id"]))
            if row_data.get("cancelable"):
                cancel_btn = QPushButton("撤单")
                cancel_btn.setObjectName("btnTableCancel")
                cancel_btn.setStyleSheet("background-color:#c0392b;color:white;border:none;border-radius:3px;padding:2px 8px;font-size:11px;")
                cancel_btn.setFixedHeight(22)
                self._bind_order_cancel(cancel_btn, row_data)
                t.setCellWidget(r, 7, self._wrap_widget(cancel_btn))
            else:
                self._add_item(t, r, 7, "-")
        t.setColumnWidth(4, 78)
        t.resizeColumnToContents(0)
        return t

    def _wrap_widget(self, widget):
        w = QWidget()
        lay = QHBoxLayout(w); lay.setContentsMargins(2, 1, 2, 1); lay.addWidget(widget)
        return w

    def _build_bottom(self):
        w = QWidget()
        lay = QVBoxLayout(w); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        sell_tab_bar = QWidget(); sell_tab_bar.setObjectName("titleBar")
        stlay = QHBoxLayout(sell_tab_bar); stlay.setContentsMargins(0, 0, 0, 0); stlay.setSpacing(0)
        btn_sell = QPushButton("卖出"); btn_sell.setObjectName("tabBtn")
        btn_sell.setProperty("active", "true"); btn_sell.setFixedHeight(34)
        stlay.addWidget(btn_sell); stlay.addStretch()
        self._sell_panel = SellPanel(self.sell_stock, self.past_hold)
        sell_list_header = QWidget()
        sell_list_header.setStyleSheet("background-color:#101c26;padding:3px 8px;")
        slhlay = QHBoxLayout(sell_list_header); slhlay.setContentsMargins(8, 3, 8, 3)
        title_lbl = QLabel("卖委托列表"); title_lbl.setObjectName("sectionTitle")
        check = QCheckBox(); check.setChecked(True)
        self._cb_sell_record = check
        check.toggled.connect(self._filter_sell_record)
        slhlay.addWidget(title_lbl); slhlay.addWidget(check); slhlay.addStretch()
        self.page_sell_record = self._build_order_table(self.sell_ordin, show_traded=True)
        lay.addWidget(sell_tab_bar); lay.addWidget(self._sell_panel)
        lay.addWidget(sell_list_header); lay.addWidget(self.page_sell_record, 1)
        return w

    def _filter_past_hold(self, checked):
        t = self.page_hold_past
        for r in range(t.rowCount()):
            s_item = t.item(r, 2); c_item = t.item(r, 3)
            if s_item and c_item:
                is_sold = (s_item.text() == "0" and c_item.text() == "0")
                t.setRowHidden(r, checked and is_sold)

    def _filter_buy_record(self, checked):
        t = self.page_buy_record
        for r in range(t.rowCount()):
            item = t.item(r, 0)
            if item:
                cancelable = bool(item.data(Qt.ItemDataRole.UserRole))
                t.setRowHidden(r, checked and not cancelable)

    def _filter_sell_record(self, checked):
        t = self.page_sell_record
        for r in range(t.rowCount()):
            item = t.item(r, 0)
            if item:
                cancelable = bool(item.data(Qt.ItemDataRole.UserRole))
                t.setRowHidden(r, checked and not cancelable)

    def _on_today_hold_header_click(self, col):
        if col not in (0, 1): return
        key = "usr" if col == 0 else "codename"
        if self._today_sort_key == key: self._today_sort_asc = not self._today_sort_asc
        else: self._today_sort_key = key; self._today_sort_asc = True
        data = sorted(self.trade_hold, key=lambda x: x.get(key, ""), reverse=not self._today_sort_asc)
        self._refill_hold_table(self.page_hold_today, data, show_op=False)

    def _on_past_hold_header_click(self, col):
        if col not in (0, 1): return
        key = "usr" if col == 0 else "codename"
        if self._past_sort_key == key: self._past_sort_asc = not self._past_sort_asc
        else: self._past_sort_key = key; self._past_sort_asc = True
        data = sorted(self.past_hold, key=lambda x: x.get(key, ""), reverse=not self._past_sort_asc)
        self._refill_past_hold(data)
        self._filter_past_hold(self._cb_past_hold.isChecked())

    def _refill_past_hold(self, data):
        t = self.page_hold_past
        scroll_val = t.verticalScrollBar().value()
        t.setUpdatesEnabled(False); t.setRowCount(0)
        for row_data in data:
            r = t.rowCount(); t.insertRow(r)
            self._add_item(t, r, 0, row_data["usr"])
            t.item(r, 0).setData(Qt.ItemDataRole.UserRole, row_data)
            self._add_item(t, r, 1, row_data["codename"])
            self._add_item(t, r, 2, str(row_data["sellable"]))
            self._add_item(t, r, 3, str(row_data["curvol"]))
            self._add_item(t, r, 4, f'{row_data["value"]/10000:,.2f}')
            self._add_item(t, r, 5, f'{row_data["cost"]:.2f}')
            profit = row_data["profit"]
            pc = "#f44336" if profit > 0 else ("#4caf50" if profit < 0 else "#e0e8f0")
            self._add_item(t, r, 6, f'{profit:,.2f}', color=pc)
            _acc = row_data.get("acc_id"); _cod = row_data.get("code","")
            _lbl = self._sell_toggle_states.get((_acc, _cod),
                   "关闭卖出" if not row_data.get("off") else "启动卖出")
            op_btn = QPushButton(_lbl)
            op_btn.setObjectName("btnCloseSell" if _lbl == "关闭卖出" else "btnStartSell")
            op_btn.setFixedHeight(24)
            op_btn.style().polish(op_btn)
            self._bind_sell_toggle(op_btn, _acc, _cod, row_data)
            t.setCellWidget(r, 7, self._wrap_widget(op_btn))
        t.setUpdatesEnabled(True)
        t.verticalScrollBar().setValue(scroll_val)
        t.resizeColumnToContents(0)

    def _on_past_hold_click(self, row, _col):
        item = self.page_hold_past.item(row, 0)
        if not item: return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data: return
        self._sell_panel.update_stock(data.get("codename",""), data.get("code",""),
            data.get("uplimit",0.0), data.get("downlimit",0.0),
            data.get("last_pr",0.0) or data.get("uplimit",0.0))

    def manual_refresh(self):
        try:
            if not hasattr(self, '_r') or not hasattr(self, '_mc'):
                print("[warn] 数据库连接未初始化，无法手动刷新右侧面板")
                return
            from data.live_data import refresh_orders
            buy, sell, trade, past, asset = refresh_orders(self._r, self._mc)
            self._apply_refresh(buy, sell, trade, past, asset)
            print("[OK] 右侧面板已手动刷新")
        except Exception as e:
            print(f"[warn] 右侧面板手动刷新失败: {e}")

    def _start_db_refresh(self):
        if self.ws_client:
            # WebSocket 模式：注册回调，不再本地直连 MongoDB
            self.ws_client.on("refresh", self._ws_refresh.emit)
            print("[OK] RightPanel 已注册 WebSocket 回调")
            return

        # 本地直连模式（fallback）
        try:
            from data.connection_pool import get_redis, get_mongo
            self._r  = get_redis(); self._mc = get_mongo(); self._r.ping()
            from PyQt6.QtCore import QThread, pyqtSignal
            outer = self
            class _Worker(QThread):
                done = pyqtSignal(list, list, list, list, list)
                def run(self):
                    while not self.isInterruptionRequested():
                        # 健康检查与自动重连
                        try:
                            outer._r.ping()
                            outer._mc['UST_Cloud'].command('ping')
                        except Exception:
                            try:
                                from data.connection_pool import get_redis, get_mongo
                                outer._r = get_redis()
                                outer._mc = get_mongo()
                            except Exception as e:
                                print(f"[warn] refresh worker reconnect failed: {e}")
                                self.msleep(5000)
                                continue
                        try:
                            from data.live_data import refresh_orders
                            self.done.emit(*refresh_orders(outer._r, outer._mc))
                        except Exception as e:
                            print(f"[warn] refresh worker: {e}")
                        self.msleep(5000)
            self._worker = _Worker()
            self._worker.done.connect(self._apply_refresh)
            self._worker.start()
            print("[OK] RightPanel 定时刷新已启动（5s，后台线程）")
        except Exception as e:
            print(f"[warn] RightPanel 数据库连接失败，右侧面板不自动刷新: {e}")

    def _on_ws_refresh(self, data):
        """WebSocket refresh 消息回调。"""
        buy   = data.get("buy", [])
        sell  = data.get("sell", [])
        trade = data.get("trade", [])
        past  = data.get("past", [])
        asset = data.get("asset", [])
        self._apply_refresh(buy, sell, trade, past, asset)

    def _apply_refresh(self, buy, sell, trade, past, asset):
        self.buy_ordin = buy; self.sell_ordin = sell
        self.trade_hold = trade; self.past_hold = past
        self._sell_panel.set_past_hold(past)
        self.usr_asset = asset
        self._refill_order_table(self.page_buy_record,  buy,  show_traded=False)
        self._refill_order_table(self.page_sell_record, sell, show_traded=True)
        if self._today_sort_key:
            trade = sorted(trade, key=lambda x: x.get(self._today_sort_key, ""), reverse=not self._today_sort_asc)
        self._refill_hold_table(self.page_hold_today, trade, show_op=False)
        if self._past_sort_key:
            past = sorted(past, key=lambda x: x.get(self._past_sort_key, ""), reverse=not self._past_sort_asc)
        self._refill_past_hold(past)
        self._refill_asset_table(self.page_asset, asset)
        self._filter_buy_record(self._cb_buy_record.isChecked())
        self._filter_sell_record(self._cb_sell_record.isChecked())
        self._filter_past_hold(self._cb_past_hold.isChecked())

    def _refill_order_table(self, table, data, show_traded):
        scroll_val = table.verticalScrollBar().value()
        table.setUpdatesEnabled(False); table.setRowCount(0)
        for row_data in data:
            r = table.rowCount(); table.insertRow(r)
            self._add_item(table, r, 0, row_data["usr"])
            table.item(r, 0).setData(Qt.ItemDataRole.UserRole, row_data.get("cancelable", False))
            self._add_item(table, r, 1, row_data["codename"])
            if show_traded:
                self._add_item(table, r, 2, str(row_data["notradevol"]))
                self._add_item(table, r, 3, str(row_data.get("total_vol",0)))
            else:
                self._add_item(table, r, 2, str(row_data["notradevol"]))
                self._add_item(table, r, 3, row_data.get("order_time",""))
            badge = StateBadge(row_data["state"])
            table.setCellWidget(r, 4, self._wrap_widget(badge))
            self._add_item(table, r, 5, f'{row_data["price"]:.2f}')
            self._add_item(table, r, 6, str(row_data["local_id"]))
            if row_data.get("cancelable"):
                btn = QPushButton("撤单")
                btn.setObjectName("btnTableCancel")
                btn.setStyleSheet("background-color:#c0392b;color:white;border:none;border-radius:3px;padding:2px 8px;font-size:11px;")
                btn.setFixedHeight(22)
                self._bind_order_cancel(btn, row_data)
                table.setCellWidget(r, 7, self._wrap_widget(btn))
            else:
                self._add_item(table, r, 7, "-")
        table.setUpdatesEnabled(True)
        table.verticalScrollBar().setValue(scroll_val)
        table.resizeColumnToContents(0)

    def _refill_hold_table(self, table, data, show_op):
        scroll_val = table.verticalScrollBar().value()
        table.setUpdatesEnabled(False); table.setRowCount(0)
        for row_data in data:
            r = table.rowCount(); table.insertRow(r)
            self._add_item(table, r, 0, row_data["usr"])
            table.item(r, 0).setData(Qt.ItemDataRole.UserRole, row_data)
            self._add_item(table, r, 1, row_data["codename"])
            self._add_item(table, r, 2, str(row_data["sellable"]))
            self._add_item(table, r, 3, str(row_data["curvol"]))
            self._add_item(table, r, 4, f'{row_data["value"]/10000:,.2f}')
            self._add_item(table, r, 5, f'{row_data["cost"]:.2f}')
            profit = row_data["profit"]
            pc = "#f44336" if profit > 0 else ("#4caf50" if profit < 0 else "#e0e8f0")
            self._add_item(table, r, 6, f'{profit:,.2f}', color=pc)
            if show_op:
                _acc = row_data.get("acc_id"); _cod = row_data.get("code","")
                _lbl = self._sell_toggle_states.get((_acc, _cod),
                       "关闭卖出" if not row_data.get("off") else "启动卖出")
                op_btn = QPushButton(_lbl)
                op_btn.setObjectName("btnCloseSell" if _lbl == "关闭卖出" else "btnStartSell")
                op_btn.setFixedHeight(24)
                op_btn.style().polish(op_btn)
                self._bind_sell_toggle(op_btn, _acc, _cod, row_data)
                table.setCellWidget(r, 7, self._wrap_widget(op_btn))
        table.setUpdatesEnabled(True)
        table.verticalScrollBar().setValue(scroll_val)
        table.resizeColumnToContents(0)

    def _refill_asset_table(self, table, data):
        scroll_val = table.verticalScrollBar().value()
        table.setUpdatesEnabled(False); table.setRowCount(0)
        for row_data in sorted(data, key=self._asset_sort_key):
            r = table.rowCount(); table.insertRow(r)
            self._add_item(table, r, 0, row_data["usr"])
            self._add_item(table, r, 1, str(row_data["avail_fund"]))
            self._add_item(table, r, 2, str(row_data["avail_asset"]))
        table.setUpdatesEnabled(True)
        table.verticalScrollBar().setValue(scroll_val)
        table.resizeColumnToContents(0)

    @staticmethod
    def _ask_white(parent, title, text):
        msg = QMessageBox(parent)
        msg.setWindowTitle(title)
        msg.setText(text)
        msg.setIcon(QMessageBox.Icon.Warning)

        cancel_btn = msg.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        ok_btn = msg.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
        msg.setDefaultButton(ok_btn)

        msg.setStyleSheet("""
            QMessageBox {
                background-color: #ffffff;
            }
            QLabel {
                color: #606266;
                font-size: 14px;
            }
            QPushButton {
                background-color: #ffffff;
                color: #606266;
                border: 1px solid #dcdfe6;
                border-radius: 4px;
                padding: 8px 20px;
                font-size: 13px;
                min-width: 60px;
            }
            QPushButton:hover {
                background-color: #ecf5ff;
                color: #409eff;
                border-color: #c6e2ff;
            }
            QPushButton[default="true"] {
                background-color: #409eff;
                color: #ffffff;
                border-color: #409eff;
            }
            QPushButton[default="true"]:hover {
                background-color: #66b1ff;
                border-color: #66b1ff;
            }
        """)
        msg.exec()
        return msg.clickedButton() == ok_btn

    @staticmethod
    def _warn_white(parent, title, text):
        msg = QMessageBox(parent)
        msg.setWindowTitle(title); msg.setText(text)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;}")
        msg.exec()

    def _bind_sell_toggle(self, btn, acc_id, code, row_data=None):
        panel = self
        def on_click():
            closing = btn.text() == "关闭卖出"
            open_val = 0 if closing else 1
            sell_type = 1 if closing else 2
            _send_ctrl({"account_id": acc_id, "code": code, "strategy": 2, "type": sell_type, "auto": 1, "open": open_val})
            # ── 写入卖出状态表 ──────────────────────────────────────
            _aid = acc_id or ""
            _cod = code or ""
            if _aid and _cod:
                _set_status(
                    code=_cod,
                    status=0 if closing else 1,
                    acc_id=_aid,
                    account=self._base_name(row_data.get("usr", "")) if row_data else _aid,
                    strategy="Auto_Sell",
                    sell_type=sell_type,
                    action_type="toggle",
                    source="past_hold"
                )
            # ───────────────────────────────────────────────────────
            if closing:
                btn.setText("启动卖出"); btn.setObjectName("btnStartSell")
                panel._sell_toggle_states[(acc_id, code)] = "启动卖出"
            else:
                btn.setText("关闭卖出"); btn.setObjectName("btnCloseSell")
                panel._sell_toggle_states[(acc_id, code)] = "关闭卖出"
            btn.style().unpolish(btn); btn.style().polish(btn)
        btn.clicked.connect(on_click)

    def daily_reset(self):
        self._cancelled_order_ids.clear()
        self._sell_toggle_states.clear()
        self._today_sort_key = None
        self._today_sort_asc = True
        self._past_sort_key = None
        self._past_sort_asc = True
        self._sell_panel.daily_reset()

    def _bind_order_cancel(self, btn, row_data):
        acc_id   = row_data.get("acc_id")
        code     = row_data.get("code", "")
        order_id = str(row_data.get("local_id", ""))
        usr      = row_data.get("usr", "")
        codename = row_data.get("codename", "")
        price    = row_data.get("price", 0)
        vol      = row_data.get("notradevol", 0)
        def on_click():
            from widgets.settings_dialog import load_settings
            if load_settings().get("confirm_cancel", True):
                msg = QMessageBox(self)
                msg.setWindowTitle("撤单确认")
                msg.setText(f"账号：{usr}\n股票：{codename}\n价格：{price:.2f}\n数量：{vol}\n报单编号：{order_id}")
                msg.setIcon(QMessageBox.Icon.Information)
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
                if msg.exec() != QMessageBox.StandardButton.Ok:
                    return
            _send_ctrl({"account_id": acc_id, "code": code, "strategy": 3, "type": 2, "auto": 0, "open": 1, "order_id": order_id})
        btn.clicked.connect(on_click)

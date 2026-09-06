import json
import os
from datetime import datetime

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QTableWidget, QTableWidgetItem,
                             QAbstractItemView, QHeaderView, QFrame,
                             QSplitter, QComboBox, QDoubleSpinBox, QSpinBox,
                             QRadioButton, QButtonGroup, QCheckBox, QSizePolicy,
                             QMenu, QAbstractSpinBox, QMessageBox,
                             QStackedWidget, QListWidget, QListWidgetItem)
from PyQt6.QtCore import Qt, QSize, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from widgets.state_badge import STATE_BG
from data.ctrl import send as _send_ctrl, set_status as _set_status
from data import ctrl as _ctrl_module
from widgets.sell_panel import SellPanel


# 指令类型映射（用于消息列表展示）
_STRATEGY_NAMES = {1: "买入", 2: "卖出", 3: "撤单"}
_SELL_TYPE_NAMES = {0: "手动卖", 1: "定时定量", 2: "定时定比例",
                    3: "低买一量", 4: "委卖跟单", 5: "封单下降比例"}
_CANCEL_TYPE_NAMES = {1: "撤单一", 2: "撤全部", 3: "撤单策略"}
_MARKET_NAMES = {1: "沪市", 2: "深市"}


class RightPanel(QWidget):
    _ws_refresh = pyqtSignal(dict)
    _new_ctrl_msg = pyqtSignal(dict)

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
        self._active_bottom = "sell_record"
        self._today_sort_key = None
        self._today_sort_asc = True
        self._past_sort_key = None
        self._past_sort_asc = True
        self._sell_toggle_states = {}
        self._cancelled_order_ids = set()  # local_id已发撤单，刷新时保留状态
        self._expanded_today = set()  # 今持仓已展开的股票代码
        self._expanded_past = set()   # 昨持仓已展开的股票代码
        self._fps = {}  # 各表格数据指纹，未变化时跳过重建（避免每 5s 重建数百 widget 卡 UI）
        self._account_map = {}  # account_id -> 账户名称
        self._stock_map = {}    # code -> 股票名称
        self._ws_refresh.connect(self._on_ws_refresh)
        self._new_ctrl_msg.connect(self._on_new_ctrl_message)
        self._build()
        self._rebuild_name_maps()
        self._load_ctrl_log()
        _ctrl_module.add_send_listener(self._on_ctrl_send)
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
        self.page_hold_today.cellClicked.connect(self._on_today_hold_click)
        self.page_hold_past.cellClicked.connect(self._on_past_hold_click)
        hdr_past = self.page_hold_past.horizontalHeader(); hdr_past.setSectionsClickable(True)
        hdr_past.sectionClicked.connect(self._on_past_hold_header_click)
        hdr_today = self.page_hold_today.horizontalHeader(); hdr_today.setSectionsClickable(True)
        hdr_today.sectionClicked.connect(self._on_today_hold_header_click)
        self.page_asset      = self._build_asset_table()
        self.page_buy_record = self._build_order_table(self.buy_ordin, show_traded=False)
        self._filter_buy_record(True)

        # 昨持仓页：顶部工具栏（一键开启/关闭卖出）+ 聚合表格
        past_container = QWidget()
        past_lay = QVBoxLayout(past_container)
        past_lay.setContentsMargins(0, 0, 0, 0)
        past_lay.setSpacing(0)
        toolbar = QWidget()
        toolbar.setStyleSheet("background-color:#101c26;")
        tool_lay = QHBoxLayout(toolbar)
        tool_lay.setContentsMargins(8, 3, 8, 3)
        tool_lay.addStretch()
        for text, open_val, bg in (("一键开启卖出", 1, "#1565c0"), ("一键关闭卖出", 0, "#c0392b")):
            b = QPushButton(text)
            b.setFixedHeight(24)
            b.setStyleSheet(
                f"QPushButton{{background:{bg};color:#fff;border:none;"
                "border-radius:3px;font-size:12px;padding:2px 12px;}}"
                f"QPushButton:hover{{background:{bg};opacity:0.85;}}")
            b.clicked.connect(lambda _, o=open_val: self._on_batch_sell_toggle(o))
            tool_lay.addWidget(b)
        past_lay.addWidget(toolbar)
        past_lay.addWidget(self.page_hold_past, 1)
        self.page_hold_past_container = past_container

        pages_map = {self.page_hold_today: "hold_today", past_container: "hold_past",
                     self.page_asset: "asset", self.page_buy_record: "buy_record"}
        for page, key in pages_map.items():
            page.setVisible(key == self._active_top)
        lay.addWidget(tab_bar)
        for page in pages_map:
            lay.addWidget(page, 1)
        return w

    def _switch_top(self, key):
        self._active_top = key
        pages = {"hold_today": self.page_hold_today, "hold_past": self.page_hold_past_container,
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

    # ── 持仓表格：按 code 聚合（汇总行 + 明细行），对齐 Web 终端 §4.4 ─────────

    @staticmethod
    def _group_holds(data):
        """按 code 聚合，组顺序保持 data 中首次出现的顺序（调用方负责排序）。"""
        by_code = {}
        for row in data:
            by_code.setdefault(row.get('code', ''), []).append(row)
        groups = []
        for code, items in by_code.items():
            tot_cur = sum(i.get('curvol', 0) for i in items)
            cost = (sum(i.get('cost', 0.0) * i.get('curvol', 0) for i in items) / tot_cur) if tot_cur else 0.0
            groups.append({
                'code':     code,
                'codename': items[0].get('codename', code),
                'sellable': sum(i.get('sellable', 0) for i in items),
                'curvol':   tot_cur,
                'value':    sum(i.get('value', 0.0) for i in items),
                'cost':     round(cost, 2),
                'profit':   round(sum(i.get('profit', 0.0) for i in items), 2),
                'items':    items,
            })
        return groups

    def _effective_sell_label(self, row_data):
        """明细行当前卖出开关文案：优先本地点击状态，否则按 off 字段。"""
        return self._sell_toggle_states.get(
            (row_data.get('acc_id'), row_data.get('code', '')),
            '关闭卖出' if not row_data.get('off') else '启动卖出')

    def _group_sell_target(self, group):
        """汇总行一键操作的目标：(按钮文案, open_val)。所有明细都是开启状态 => 一键关闭。"""
        for it in group['items']:
            if self._effective_sell_label(it) == '启动卖出':
                return '一键开启卖出', 1
        return '一键关闭卖出', 0

    def _fill_hold_grouped(self, t, data, show_op, expanded):
        scroll_val = t.verticalScrollBar().value()
        t.setUpdatesEnabled(False)
        t.setRowCount(0)
        for g in self._group_holds(data):
            # 今持仓：过滤已清仓（可卖/持仓均为 0）的股票，与昨持仓过滤规则一致
            if not show_op and g['sellable'] == 0 and g['curvol'] == 0:
                continue
            code = g['code']
            is_exp = code in expanded
            # 汇总行
            r = t.rowCount(); t.insertRow(r)
            arrow = '▼' if is_exp else '▶'
            self._add_item(t, r, 0, f"{arrow} {code}")
            t.item(r, 0).setData(Qt.ItemDataRole.UserRole, ('group', g))
            self._add_item(t, r, 1, g['codename'])
            self._add_item(t, r, 2, str(g['sellable']))
            self._add_item(t, r, 3, str(g['curvol']))
            self._add_item(t, r, 4, f"{g['value']/10000:,.2f}")
            self._add_item(t, r, 5, f"{g['cost']:.2f}")
            profit = g['profit']
            pc = "#f44336" if profit > 0 else ("#4caf50" if profit < 0 else "#e0e8f0")
            self._add_item(t, r, 6, f"{profit:,.2f}", color=pc)
            if show_op:
                lbl, _open_val = self._group_sell_target(g)
                op_btn = QPushButton(lbl)
                op_btn.setObjectName("btnCloseSell" if _open_val == 0 else "btnStartSell")
                op_btn.setFixedHeight(24)
                op_btn.style().polish(op_btn)
                self._bind_group_sell_toggle(op_btn, g)
                t.setCellWidget(r, 7, self._wrap_widget(op_btn))
            # 明细行
            for it in g['items']:
                dr = t.rowCount(); t.insertRow(dr)
                self._add_item(t, dr, 0, '    ' + self._base_name(it.get('usr', '')))
                t.item(dr, 0).setData(Qt.ItemDataRole.UserRole, ('detail', it))
                self._add_item(t, dr, 1, it.get('codename', ''))
                self._add_item(t, dr, 2, str(it.get('sellable', 0)))
                self._add_item(t, dr, 3, str(it.get('curvol', 0)))
                self._add_item(t, dr, 4, f"{it.get('value', 0.0)/10000:,.2f}")
                self._add_item(t, dr, 5, f"{it.get('cost', 0.0):.2f}")
                ip = it.get('profit', 0.0)
                ipc = "#f44336" if ip > 0 else ("#4caf50" if ip < 0 else "#e0e8f0")
                self._add_item(t, dr, 6, f"{ip:,.2f}", color=ipc)
                if show_op:
                    _acc = it.get('acc_id'); _cod = it.get('code', '')
                    _lbl = self._effective_sell_label(it)
                    op_btn = QPushButton(_lbl)
                    op_btn.setObjectName("btnCloseSell" if _lbl == "关闭卖出" else "btnStartSell")
                    op_btn.setFixedHeight(24)
                    op_btn.style().polish(op_btn)
                    self._bind_sell_toggle(op_btn, _acc, _cod, it)
                    t.setCellWidget(dr, 7, self._wrap_widget(op_btn))
                t.setRowHidden(dr, not is_exp)
        t.setUpdatesEnabled(True)
        t.verticalScrollBar().setValue(scroll_val)
        t.resizeColumnToContents(0)

    def _build_hold_table(self, data, show_op):
        headers = ["帐号/代码", "股票名称", "可卖数量", "持仓数量", "市值(万)", "持仓成本", "盈亏"]
        if show_op: headers.append("操作")
        t = self._make_table(headers)
        expanded = self._expanded_past if show_op else self._expanded_today
        data = sorted(data, key=lambda r: r.get('code', ''))  # 默认按代码升序
        self._fill_hold_grouped(t, data, show_op, expanded)
        t.setColumnWidth(4, 78)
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
        self._fill_order_rows(t, data, show_traded)
        t.setColumnWidth(4, 78)
        return t

    def _fill_order_rows(self, t, data, show_traded):
        """用纯 QTableWidgetItem 渲染（不用 cell widget），拖动滚动/切换页不卡。"""
        scroll_val = t.verticalScrollBar().value()
        t.setUpdatesEnabled(False); t.setRowCount(0)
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
            state = row_data["state"]
            badge = QTableWidgetItem(state)
            badge.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setForeground(QColor("#ffffff"))
            badge.setBackground(QColor(STATE_BG.get(state, "#546e7a")))
            t.setItem(r, 4, badge)
            self._add_item(t, r, 5, f'{row_data["price"]:.2f}')
            self._add_item(t, r, 6, str(row_data["local_id"]))
            if row_data.get("cancelable"):
                already_sent = str(row_data.get("local_id", "")) in self._cancelled_order_ids
                btn = QPushButton("已撤单" if already_sent else "撤单")
                btn.setObjectName("btnTableCancelSent" if already_sent else "btnTableCancel")
                btn.setStyleSheet(
                    "background-color:#1565c0;color:#90caf9;border:none;border-radius:3px;padding:2px 8px;font-size:11px;"
                    if already_sent else
                    "background-color:#c0392b;color:white;border:none;border-radius:3px;padding:2px 8px;font-size:11px;"
                )
                btn.setFixedHeight(22)
                self._bind_order_cancel(btn, row_data)
                t.setCellWidget(r, 7, self._wrap_widget(btn))
            else:
                self._add_item(t, r, 7, "-")
        t.setUpdatesEnabled(True)
        t.verticalScrollBar().setValue(scroll_val)
        t.resizeColumnToContents(0)

    def _bind_order_cancel(self, btn, row_data):
        order_id = str(row_data.get("local_id", ""))
        def on_click():
            if btn.text() == "已撤单":
                self._cancelled_order_ids.discard(order_id)
                btn.setText("撤单"); btn.setObjectName("btnTableCancel")
                btn.setStyleSheet("background-color:#c0392b;color:white;border:none;border-radius:3px;padding:2px 8px;font-size:11px;")
                return
            if self._do_order_cancel(row_data):
                self._cancelled_order_ids.add(order_id)
                btn.setText("已撤单"); btn.setObjectName("btnTableCancelSent")
                btn.setStyleSheet("background-color:#1565c0;color:#90caf9;border:none;border-radius:3px;padding:2px 8px;font-size:11px;")
        btn.clicked.connect(on_click)

    def _wrap_widget(self, widget):
        w = QWidget()
        lay = QHBoxLayout(w); lay.setContentsMargins(2, 1, 2, 1); lay.addWidget(widget)
        return w

    def _switch_bottom(self, key):
        self._active_bottom = key
        idx = 0 if key == "sell_record" else 1
        self._bottom_stack.setCurrentIndex(idx)
        # 复选框只在卖委托列表页有意义
        self._cb_sell_record.setVisible(key == "sell_record")
        for k, btn in self._bottom_btns.items():
            active = (k == key)
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn); btn.style().polish(btn)

    def _build_message_list(self):
        lw = QListWidget()
        lw.setObjectName("messageList")
        lw.setSpacing(2)
        lw.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lw.setStyleSheet("""
            QListWidget { background-color: #0f1a25; border: none; outline: none; }
            QListWidget::item { border: none; background: transparent; padding: 1px 3px; }
            QListWidget::item:selected { background-color: #1a4a7a; }
        """)
        return lw

    def _rebuild_name_maps(self):
        """从最新持仓/委托数据重建 account_id/code 到名称的映射。"""
        self._account_map.clear()
        self._stock_map.clear()
        for row in self.trade_hold + self.past_hold + self.buy_ordin + self.sell_ordin:
            aid = row.get("acc_id")
            if aid is not None:
                name = self._base_name(row.get("usr", ""))
                self._account_map[aid] = name
                self._account_map[str(aid)] = name
                self._account_map[int(aid)] = name
            code = row.get("code", "")
            if code:
                self._stock_map[code] = row.get("codename", code)

    def _on_ctrl_send(self, payload):
        """data.ctrl.send() 的监听器，跨线程通过信号转发到主线程。"""
        self._new_ctrl_msg.emit(payload)

    def _on_new_ctrl_message(self, payload):
        """在主线程中把一条指令解析并插入消息列表。"""
        try:
            ts, account, code, action, status, color = self._parse_payload(payload)
        except Exception as e:
            print(f"[right_panel] 解析指令消息失败: {e}")
            return
        self._insert_message(ts, account, code, action, status, color)

    def _parse_payload(self, payload):
        send_time = payload.get("send_time", "")
        if send_time:
            try:
                ts = datetime.strptime(send_time[:19], "%Y-%m-%d %H:%M:%S")
            except Exception:
                ts = datetime.now()
        else:
            ts = datetime.now()

        aid = payload.get("account_id") if "account_id" in payload else payload.get("acc_id")
        account = "全部账号"
        if aid is not None:
            account = self._account_map.get(aid)
            if not account:
                account = self._account_map.get(str(aid))
            if not account:
                account = self._account_map.get(int(aid) if isinstance(aid, str) and str(aid).isdigit() else str(aid))
            if not account:
                account = f"账号{aid}"

        code = payload.get("code", "")

        try:
            strategy = int(payload.get("strategy", 0))
        except Exception:
            strategy = 0
        try:
            type_ = int(payload.get("type",
                         payload.get("sell_type",
                         payload.get("cancel_type", 0))))
        except Exception:
            type_ = 0
        try:
            auto = int(payload.get("auto", 0))
        except Exception:
            auto = 0
        try:
            open_ = int(payload.get("open", 0))
        except Exception:
            open_ = 0
        try:
            market = int(payload.get("market", 0))
        except Exception:
            market = 0
        order_id = payload.get("order_id", "")

        if strategy == 1:
            if type_ == 10:
                mkt = _MARKET_NAMES.get(market, "")
                verb = "开启" if open_ else "关闭"
                action = f'点击“{verb}自动买入({mkt})”'
                status = verb
                color = "#4caf50" if open_ else "#ff9800"
            else:
                action = "买入指令"
                status = "执行" if open_ else "关闭"
                color = "#4caf50" if open_ else "#ff9800"
        elif strategy == 2:
            stype = _SELL_TYPE_NAMES.get(type_, f"类型{type_}")
            if auto:
                verb = "开启" if open_ else "关闭"
                action = f'点击“{verb}自动卖({stype})”'
                status = verb
                color = "#4caf50" if open_ else "#ff9800"
            else:
                if open_:
                    action = "执行手动卖" if type_ == 0 else f"执行自动卖({stype})"
                    status = "执行"
                    color = "#4caf50"
                else:
                    action = f"取消自动卖({stype})"
                    status = "取消"
                    color = "#ff9800"
        elif strategy == 3:
            ctype = _CANCEL_TYPE_NAMES.get(type_, f"类型{type_}")
            if type_ == 3:
                verb = "开启" if open_ else "关闭"
                action = f'点击“{verb}{ctype}”'
                status = verb
                color = "#4caf50" if open_ else "#ff9800"
            else:
                extra = f"（报单编号 {order_id}）" if order_id else ""
                action = f"执行{ctype}{extra}"
                status = "执行撤单"
                color = "#f44336"
        else:
            action = "未知指令"
            status = "-"
            color = "#e0e8f0"

        return ts, account, code, action, status, color

    def _insert_message(self, ts, account, code, action, status, color):
        text = f"{account} {code} {action}"
        ts_str = ts.strftime("%Y%m%d %H:%M:%S")

        lbl = QLabel()
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setText(
            f'<table width="100%" cellspacing="0" cellpadding="0">'
            f'<tr>'
            f'<td style="color:{color};font-size:12px;">{text}</td>'
            f'<td align="right" style="color:#8aa0b8;font-size:11px;white-space:nowrap;">{ts_str}</td>'
            f'</tr></table>'
        )
        lbl.setStyleSheet("background-color:#152233;border-radius:3px;padding:2px 6px;")
        lbl.setFixedHeight(20)

        item = QListWidgetItem()
        item.setSizeHint(QSize(0, 22))
        self.page_message_list.insertItem(0, item)
        self.page_message_list.setItemWidget(item, lbl)

        while self.page_message_list.count() > 500:
            self.page_message_list.takeItem(self.page_message_list.count() - 1)

    def _load_ctrl_log(self, limit=300):
        """启动时从历史 ctrl.log 回填消息列表。"""
        try:
            from data.ctrl import _LOG_PATH as CTRL_LOG_PATH
            if not os.path.exists(CTRL_LOG_PATH):
                return
            with open(CTRL_LOG_PATH, "r", encoding="utf-8") as f:
                lines = f.readlines()
            lines = lines[-limit:]
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                idx = line.rfind(" | ")
                if idx == -1:
                    continue
                ts_part = line[:idx]
                json_part = line[idx + 3:]
                if not json_part.startswith("{"):
                    continue
                try:
                    payload = json.loads(json_part)
                except Exception:
                    continue
                if not isinstance(payload, dict):
                    continue
                # 提取日志前缀中的时间戳
                send_time = ts_part.split(" | ")[0]
                payload["send_time"] = send_time
                self._on_new_ctrl_message(payload)
        except Exception as e:
            print(f"[right_panel] 加载 ctrl.log 失败: {e}")

    def _build_bottom(self):
        w = QWidget()
        lay = QVBoxLayout(w); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)

        # 卖出面板始终显示
        self._sell_panel = SellPanel(self.sell_stock, self.past_hold)
        lay.addWidget(self._sell_panel)

        # 列表头部 Tab：卖委托列表 / 消息列表 + 过滤复选框
        list_header = QWidget()
        list_header.setStyleSheet("background-color:#101c26;padding:3px 8px;")
        lhlay = QHBoxLayout(list_header); lhlay.setContentsMargins(8, 3, 8, 3); lhlay.setSpacing(0)
        self._bottom_btns = {}
        for key, label in (("sell_record", "卖委托列表"), ("message", "消息列表")):
            btn = QPushButton(label); btn.setObjectName("tabBtn")
            btn.setProperty("active", "true" if key == self._active_bottom else "false")
            btn.setFixedHeight(30)
            btn.clicked.connect(lambda _, k=key: self._switch_bottom(k))
            self._bottom_btns[key] = btn; lhlay.addWidget(btn)
        lhlay.addStretch()
        check = QCheckBox(); check.setChecked(True)
        self._cb_sell_record = check
        check.toggled.connect(self._filter_sell_record)
        lhlay.addWidget(check)
        lay.addWidget(list_header)

        # 卖委托列表与消息列表共用同一区域
        self._bottom_stack = QStackedWidget()
        self.page_sell_record = self._build_order_table(self.sell_ordin, show_traded=True)
        self.page_message_list = self._build_message_list()
        self._bottom_stack.addWidget(self.page_sell_record)
        self._bottom_stack.addWidget(self.page_message_list)
        lay.addWidget(self._bottom_stack, 1)
        return w

    def _filter_past_hold(self, checked):
        """仅显示当前量>0：按汇总行的合计量隐藏整组（含明细行）。"""
        t = self.page_hold_past
        for r in range(t.rowCount()):
            item = t.item(r, 0)
            if not item:
                continue
            payload = item.data(Qt.ItemDataRole.UserRole)
            if not payload:
                continue
            kind, data = payload
            if kind == 'group':
                is_sold = (data.get('sellable', 0) == 0 and data.get('curvol', 0) == 0)
                t.setRowHidden(r, checked and is_sold)
            else:
                # 明细行：组隐藏或组未展开时隐藏
                group_hidden = checked and self._group_sold_out(t, r)
                t.setRowHidden(r, group_hidden or data.get('code', '') not in self._expanded_past)

    @staticmethod
    def _group_sold_out(t, detail_row):
        """向上找明细行所属的汇总行，返回该组是否已清仓。"""
        for r in range(detail_row - 1, -1, -1):
            item = t.item(r, 0)
            payload = item.data(Qt.ItemDataRole.UserRole) if item else None
            if payload and payload[0] == 'group':
                g = payload[1]
                return g.get('sellable', 0) == 0 and g.get('curvol', 0) == 0
        return False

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
        key = "code" if col == 0 else "codename"
        if self._today_sort_key == key: self._today_sort_asc = not self._today_sort_asc
        else: self._today_sort_key = key; self._today_sort_asc = True
        self._refill_hold_table(self.page_hold_today, self._sort_groups(self.trade_hold, key, self._today_sort_asc), show_op=False)

    def _on_past_hold_header_click(self, col):
        if col not in (0, 1): return
        key = "code" if col == 0 else "codename"
        if self._past_sort_key == key: self._past_sort_asc = not self._past_sort_asc
        else: self._past_sort_key = key; self._past_sort_asc = True
        self._refill_past_hold(self._sort_groups(self.past_hold, key, self._past_sort_asc))
        self._filter_past_hold(self._cb_past_hold.isChecked())
    
    def _sort_groups(self, data, key, asc):
        """按组维度排序：先排组（code/codename），组内明细保持原顺序，再展平。"""
        groups = self._group_holds(data)
        groups.sort(key=lambda g: g.get(key, ''), reverse=not asc)
        return [it for g in groups for it in g['items']]

    def _sorted_holds(self, data, key, asc):
        """应用当前排序状态；无排序时默认按 code 升序。"""
        return self._sort_groups(data, key or 'code', asc if key else True)

    def _refill_past_hold(self, data):
        self._fill_hold_grouped(self.page_hold_past, data, True, self._expanded_past)

    def _on_today_hold_click(self, row, _col):
        self._on_hold_click(self.page_hold_today, row, self._expanded_today,
                            self.trade_hold, show_op=False)

    def _on_past_hold_click(self, row, _col):
        self._on_hold_click(self.page_hold_past, row, self._expanded_past,
                            self.past_hold, show_op=True)

    def _on_hold_click(self, t, row, expanded, data, show_op):
        """点击汇总行：展开/折叠明细；点击明细行：填充右侧卖出表单。"""
        item = t.item(row, 0)
        if not item:
            return
        payload = item.data(Qt.ItemDataRole.UserRole)
        if not payload:
            return
        kind, d = payload
        if kind == 'group':
            code = d.get('code', '')
            if code in expanded:
                expanded.discard(code)
            else:
                expanded.add(code)
            if show_op:
                self._refill_past_hold(self._sorted_holds(data, self._past_sort_key, self._past_sort_asc))
                self._filter_past_hold(self._cb_past_hold.isChecked())
            else:
                self._refill_hold_table(t, self._sorted_holds(data, self._today_sort_key, self._today_sort_asc), show_op=False)
            return
        self._sell_panel.update_stock(d.get("codename", ""), d.get("code", ""),
            d.get("uplimit", 0.0), d.get("downlimit", 0.0),
            d.get("last_pr", 0.0) or d.get("uplimit", 0.0))

    def _send_sell_toggle(self, it, open_val):
        """单账户开启/关闭卖出：发指令 + 写状态 + 更新本地状态表。"""
        acc_id = it.get('acc_id')
        code = it.get('code', '')
        sell_type = 1 if open_val == 0 else 2
        _send_ctrl({"account_id": acc_id, "code": code, "strategy": 2,
                    "type": sell_type, "auto": 1, "open": open_val})
        if acc_id and code:
            _set_status(
                code=code,
                status=open_val,
                acc_id=acc_id,
                account=self._base_name(it.get("usr", "")),
                strategy="Auto_Sell",
                sell_type=sell_type,
                action_type="toggle",
                source="past_hold"
            )
        self._sell_toggle_states[(acc_id, code)] = "关闭卖出" if open_val else "启动卖出"

    def _bind_group_sell_toggle(self, btn, group):
        """汇总行一键开启/关闭卖出：作用于该股票下所有 sellable>0 且状态不一致的账户。"""
        def on_click():
            _lbl, open_val = self._group_sell_target(group)
            for it in group['items']:
                if it.get('sellable', 0) <= 0:
                    continue
                cur = self._effective_sell_label(it)
                if (open_val == 1 and cur == '启动卖出') or (open_val == 0 and cur == '关闭卖出'):
                    self._send_sell_toggle(it, open_val)
            self._refill_past_hold(self._sorted_holds(self.past_hold, self._past_sort_key, self._past_sort_asc))
            self._filter_past_hold(self._cb_past_hold.isChecked())
        btn.clicked.connect(on_click)

    def _on_batch_sell_toggle(self, open_val):
        """工具栏一键开启/关闭卖出：作用于可见（过滤后）昨持仓中 sellable>0 且状态不一致的明细。"""
        targets = []
        for g in self._group_holds(self.past_hold):
            if self._cb_past_hold.isChecked() and g['sellable'] == 0 and g['curvol'] == 0:
                continue
            for it in g['items']:
                if it.get('sellable', 0) <= 0:
                    continue
                cur = self._effective_sell_label(it)
                if (open_val == 1 and cur == '启动卖出') or (open_val == 0 and cur == '关闭卖出'):
                    targets.append(it)
        verb = "开启" if open_val else "关闭"
        if not targets:
            self._warn_white(self, "提示", f"没有需要{verb}卖出的持仓")
            return
        lines = sorted(f"{self._base_name(t.get('usr', ''))}  {t.get('code', '')}"
                       f"  {t.get('codename', '')}  可卖 {t.get('sellable', 0)}"
                       for t in targets)
        if not self._ask_white(self, f"一键{verb}卖出确认",
                               f"将对以下 {len(targets)} 条持仓{verb}卖出：\n\n" + "\n".join(lines)):
            return
        for it in targets:
            self._send_sell_toggle(it, open_val)
        self._refill_past_hold(self._sorted_holds(self.past_hold, self._past_sort_key, self._past_sort_asc))
        self._filter_past_hold(self._cb_past_hold.isChecked())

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

    @staticmethod
    def _fingerprint(data):
        return json.dumps(data, sort_keys=True, default=str, ensure_ascii=False)

    def _data_changed(self, key, data):
        """数据指纹对比：返回 True 表示有变化（并更新指纹）。"""
        fp = self._fingerprint(data)
        if self._fps.get(key) == fp:
            return False
        self._fps[key] = fp
        return True

    def _apply_refresh(self, buy, sell, trade, past, asset):
        self.buy_ordin = buy; self.sell_ordin = sell
        self.trade_hold = trade; self.past_hold = past
        self._sell_panel.set_past_hold(past)
        self.usr_asset = asset
        self._rebuild_name_maps()
        # 数据没变化的表格跳过重建，避免每 5s 销毁/创建数百个 widget 卡住拖动
        if self._data_changed('buy', buy):
            self._refill_order_table(self.page_buy_record,  buy,  show_traded=False)
        if self._data_changed('sell', sell):
            self._refill_order_table(self.page_sell_record, sell, show_traded=True)
        trade = self._sorted_holds(trade, self._today_sort_key, self._today_sort_asc)
        if self._data_changed('today', trade):
            self._refill_hold_table(self.page_hold_today, trade, show_op=False)
        past = self._sorted_holds(past, self._past_sort_key, self._past_sort_asc)
        if self._data_changed('past', past):
            self._refill_past_hold(past)
        if self._data_changed('asset', asset):
            self._refill_asset_table(self.page_asset, asset)
        self._filter_buy_record(self._cb_buy_record.isChecked())
        self._filter_sell_record(self._cb_sell_record.isChecked())
        self._filter_past_hold(self._cb_past_hold.isChecked())

    def _refill_order_table(self, table, data, show_traded):
        self._fill_order_rows(table, data, show_traded)

    def _refill_hold_table(self, table, data, show_op):
        expanded = self._expanded_past if show_op else self._expanded_today
        self._fill_hold_grouped(table, data, show_op, expanded)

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
        self._expanded_today.clear()
        self._expanded_past.clear()
        self._fps.clear()
        self._today_sort_key = None
        self._today_sort_asc = True
        self._past_sort_key = None
        self._past_sort_asc = True
        self._account_map.clear()
        self._stock_map.clear()
        if hasattr(self, "page_message_list"):
            self.page_message_list.clear()
        self._sell_panel.daily_reset()

    def closeEvent(self, event):
        _ctrl_module.remove_send_listener(self._on_ctrl_send)
        event.accept()

    def _do_order_cancel(self, row_data):
        acc_id   = row_data.get("acc_id")
        code     = row_data.get("code", "")
        order_id = str(row_data.get("local_id", ""))
        usr      = row_data.get("usr", "")
        codename = row_data.get("codename", "")
        price    = row_data.get("price", 0)
        vol      = row_data.get("notradevol", 0)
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
                return False
        _send_ctrl({"account_id": acc_id, "code": code, "strategy": 3, "type": 1, "auto": 0, "open": 1, "order_id": order_id})
        return True

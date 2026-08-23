from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QHeaderView, QMessageBox
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor
from data.ctrl import send as _send_ctrl
from data import buy_task as _buy_task


class BuyPanel(QWidget):
    """左侧买入界面面板。

    包含 5 个子模块：
    1. 自动买入管理 —— 账户级自动买入总开关（已实现）。
    2. 股票类型管理 —— 预留。
    3. 打板策略 —— 已实现（widgets/board_strategy_panel.py）。
    4. 手动买入 —— 已实现（widgets/priced_buy_panel.py，手动/定时定量买入卡片）。
    5. 资金划转 —— 预留。
    """

    TABS = [
        ("auto_buy", "自动买入管理"),
        ("stock_type", "股票类型管理"),
        ("board_strategy", "打板策略"),
        ("manual_buy", "手动买入"),
        ("fund_transfer", "资金划转"),
    ]

    def __init__(self, parent=None, account_ids=None, account_names=None):
        super().__init__(parent)
        self.setObjectName("buyPanel")
        self._active_key = "auto_buy"
        self._buttons = {}
        self._pages = {}
        self._account_ids = account_ids or []
        self._account_names = account_names or {}
        self._auto_buy_states = {}  # (acc_id, market) -> value
        self._last_accounts = {}     # 最近一次刷新到的账户列表（用于确认弹窗显示名称）
        self._build()
        self._start_refresh()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 子标签栏 ──────────────────────────────────────────────────────
        tab_bar = QWidget()
        tab_bar.setObjectName("buySubTabBar")
        tlay = QHBoxLayout(tab_bar)
        tlay.setContentsMargins(0, 0, 0, 0)
        tlay.setSpacing(0)

        self._stack = QStackedWidget()
        self._stack.setObjectName("buyStack")

        for key, label in self.TABS:
            btn = QPushButton(label)
            btn.setObjectName("buySubTabBtn")
            btn.setProperty("active", "true" if key == self._active_key else "false")
            btn.setFixedHeight(32)
            btn.clicked.connect(lambda _, k=key: self._switch(k))
            self._buttons[key] = btn
            tlay.addWidget(btn)

            page = self._build_page(key, label)
            self._pages[key] = page
            self._stack.addWidget(page)

        tlay.addStretch()

        root.addWidget(tab_bar)
        root.addWidget(self._stack, 1)

    def _build_page(self, key: str, label: str) -> QWidget:
        if key == "auto_buy":
            return self._build_auto_buy_page(label)
        if key == "board_strategy":
            from widgets.board_strategy_panel import BoardStrategyPanel
            return BoardStrategyPanel(self._load_accounts)
        if key == "manual_buy":
            from widgets.priced_buy_panel import PricedBuyPanel
            return PricedBuyPanel(self._load_accounts)
        return self._build_placeholder_page(label)

    def _build_placeholder_page(self, label: str) -> QWidget:
        """通用占位页：功能待开发。"""
        w = QWidget()
        w.setObjectName("buyPlaceholderPage")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        icon_lbl = QLabel("🔒")
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet("font-size: 28px; color: #4a6a8a;")

        text_lbl = QLabel("功能待开发")
        text_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_lbl.setObjectName("buyPlaceholderLabel")

        sub_lbl = QLabel(f"{label} 模块待实现")
        sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_lbl.setObjectName("buyPlaceholderSubLabel")

        lay.addStretch()
        lay.addWidget(icon_lbl)
        lay.addWidget(text_lbl)
        lay.addWidget(sub_lbl)
        lay.addStretch()
        return w

    def _build_auto_buy_page(self, label: str) -> QWidget:
        """自动买入管理：按账户+市场展示并切换自动买入总开关。"""
        w = QWidget()
        w.setObjectName("buyAutoBuyPage")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        title = QLabel(label)
        title.setObjectName("buyPageTitle")
        lay.addWidget(title)

        # ── 一键批量工具栏（对齐 Web 终端：一键开启/关闭上海/深圳）────────
        toolbar = QWidget()
        tbl = QHBoxLayout(toolbar)
        tbl.setContentsMargins(0, 0, 0, 0)
        tbl.setSpacing(6)
        for text, market, open_val, bg in (
                ("一键开启上海", 1, 1, "#27ae60"), ("一键关闭上海", 1, 0, "#c0392b"),
                ("一键开启深圳", 2, 1, "#27ae60"), ("一键关闭深圳", 2, 0, "#c0392b")):
            b = QPushButton(text)
            b.setFixedHeight(24)
            b.setStyleSheet(
                f"QPushButton{{background:{bg};color:#fff;border:none;"
                "border-radius:3px;font-size:12px;padding:2px 10px;}}"
                f"QPushButton:hover{{background:{bg};opacity:0.85;}}")
            b.clicked.connect(lambda _, m=market, o=open_val: self._on_batch_toggle(m, o))
            tbl.addWidget(b)
        tbl.addStretch()
        lay.addWidget(toolbar)

        self._auto_buy_table = QTableWidget(0, 5)
        self._auto_buy_table.setObjectName("buyAutoBuyTable")
        self._auto_buy_table.setHorizontalHeaderLabels(
            ["账号", "上海状态", "上海操作", "深圳状态", "深圳操作"])
        self._auto_buy_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._auto_buy_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._auto_buy_table.setAlternatingRowColors(True)
        self._auto_buy_table.verticalHeader().setVisible(False)

        # 账号列自适应剩余空间，状态/操作列固定宽度，避免滚动条出现时操作列长度变化
        header = self._auto_buy_table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self._auto_buy_table, 1)

        hint = QLabel("提示：key 不存在时默认开启自动买入；兼容 SH/SZ{acc_id}StopBuy 与 StopBuy:{market}:{acc_id} 两种 key 格式，写入时同时更新。")
        hint.setObjectName("buyHintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        return w

    def _on_batch_toggle(self, market: int, open_val: int):
        """一键批量开启/关闭某市场的自动买入（对齐 Web 终端：聚合一条指令）。"""
        accounts = self._last_accounts or self._load_accounts()
        if not accounts:
            QMessageBox.warning(self, "无账户", "未获取到可用账户列表")
            return
        market_name = "上海" if market == 1 else "深圳"
        verb = "开启" if open_val else "关闭"
        names = "、".join(str(n) for n in accounts.values())
        msg = QMessageBox(self)
        msg.setWindowTitle(f"确认一键{verb}")
        msg.setText(f"是否一键{verb}以下账户的{market_name}自动买入？\n\n{names}")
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
        if msg.exec() != QMessageBox.StandardButton.Ok:
            return
        try:
            _buy_task.batch_toggle_auto_buy(list(accounts.keys()), market, open_val)
        except Exception as e:
            QMessageBox.critical(self, "批量操作失败", str(e))
            return
        new_value = 3 if open_val == 1 else 2
        for aid in accounts:
            self._auto_buy_states[(aid, market)] = new_value
        print(f"[BuyPanel] 一键{verb}{market_name}自动买入: {list(accounts.keys())}")
        self._refresh_auto_buy_table()

    def _switch(self, key: str):
        self._active_key = key
        for k, btn in self._buttons.items():
            active = (k == key)
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._stack.setCurrentWidget(self._pages[key])

    def _start_refresh(self):
        self._refresh_auto_buy_table()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_auto_buy_table)
        self._timer.start(5000)

    def _load_accounts(self) -> dict:
        """加载账户列表。优先使用外部传入的 account_ids；否则从 MongoDB 读取允许账户。"""
        if self._account_ids:
            return {aid: self._account_names.get(aid, f"账号{aid}")
                    for aid in sorted(self._account_ids)}
        try:
            from data.connection_pool import get_mongo
            from data.live_data import _ALLOWED_ASSET_IDS
            mc = get_mongo()
            ust = mc["UST_Cloud"]
            accounts = {}
            for d in ust["accountinfo"].find({}, {"account_id": 1, "account_name": 1, "_id": 0}):
                aid = d.get("account_id")
                if aid in _ALLOWED_ASSET_IDS:
                    accounts[aid] = d.get("account_name") or f"账号{aid}"
            return dict(sorted(accounts.items()))
        except Exception as e:
            print(f"[BuyPanel] 加载账户列表失败: {e}")
            return {}

    def _get_market_value(self, status_map: dict, acc_id, market):
        """获取某账户某市场的自动买入状态值。"""
        local = self._auto_buy_states.get((acc_id, market))
        key = f"{acc_id}_{market}"
        if status_map and key in status_map:
            remote = status_map[key].get("value")
            if remote is not None:
                return remote
        return local if local is not None else 1  # 默认开启

    def _make_toggle_btn(self, acc_id, market, value):
        """根据当前状态生成操作按钮。"""
        if value in (1, 3):
            btn_text = "关闭自动买入"
            bg = "#e53935"
        elif value == 2:
            btn_text = "开启自动买入"
            bg = "#1565c0"
        else:
            btn_text = "重置"
            bg = "#546e7a"

        btn = QPushButton(btn_text)
        btn.setStyleSheet(
            f"background-color:{bg};color:white;border:none;border-radius:3px;"
            "padding:3px 10px;font-size:12px;"
        )
        btn.setFixedWidth(90)
        btn.setFixedHeight(24)
        btn.clicked.connect(lambda _, a=acc_id, m=market, v=value: self._on_auto_buy_toggle(a, m, v))
        return btn

    def _add_status_item(self, row, col, value):
        if value in (1, 3):
            text, color = "开启", "#4caf50"
        elif value == 2:
            text, color = "关闭", "#f44336"
        else:
            text, color = "未知", "#8aa0b8"
        item = QTableWidgetItem(text)
        item.setForeground(QColor(color))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._auto_buy_table.setItem(row, col, item)

    def _refresh_auto_buy_table(self):
        """刷新自动买入状态表格：一行一个账号，分别显示上海/深圳状态与操作。"""
        accounts = self._load_accounts()

        # 读取 Redis 中的自动买入状态
        status_map = {}
        if accounts:
            try:
                status_map = _buy_task.get_auto_buy_status(list(accounts.keys()))
            except Exception as e:
                print(f"[BuyPanel] 读取自动买入状态失败: {e}")
        if not accounts:
            # 无账号时显示示例行
            accounts = {3: "账号3"}
            self._auto_buy_states[(3, 1)] = 1
            self._auto_buy_states[(3, 2)] = 2
        self._last_accounts = accounts

        self._auto_buy_table.setRowCount(0)
        for r, (acc_id, name) in enumerate(accounts.items()):
            self._auto_buy_table.insertRow(r)
            name_item = QTableWidgetItem(str(name))
            name_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._auto_buy_table.setItem(r, 0, name_item)

            sh_value = self._get_market_value(status_map, acc_id, 1)
            sz_value = self._get_market_value(status_map, acc_id, 2)

            self._add_status_item(r, 1, sh_value)
            self._auto_buy_table.setCellWidget(r, 2, self._wrap_widget(self._make_toggle_btn(acc_id, 1, sh_value)))
            self._add_status_item(r, 3, sz_value)
            self._auto_buy_table.setCellWidget(r, 4, self._wrap_widget(self._make_toggle_btn(acc_id, 2, sz_value)))

        # 固定列宽：状态列 60，操作列 100
        self._auto_buy_table.setColumnWidth(1, 60)
        self._auto_buy_table.setColumnWidth(2, 100)
        self._auto_buy_table.setColumnWidth(3, 60)
        self._auto_buy_table.setColumnWidth(4, 100)

    def _confirm_auto_buy(self, name: str, market_name: str, will_open: bool) -> bool:
        """弹出确认对话框，类似图片中的二次确认。"""
        action = "开启" if will_open else "关闭"
        msg = QMessageBox(self)
        msg.setWindowTitle(f"确认{action}自动买入")
        msg.setText(f"是否{action}账户 \"{name}\" 的{market_name}自动买入？")
        msg.setIcon(QMessageBox.Icon.Question)

        cancel_btn = msg.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        ok_btn = msg.addButton("确认", QMessageBox.ButtonRole.AcceptRole)
        msg.setDefaultButton(ok_btn)

        msg.setStyleSheet("""
            QMessageBox { background-color: #ffffff; border-radius: 6px; }
            QLabel { color: #333333; font-size: 14px; }
            QPushButton {
                background-color: #ffffff; color: #606266;
                border: 1px solid #dcdfe6; border-radius: 4px;
                padding: 8px 20px; font-size: 13px; min-width: 60px;
            }
            QPushButton:hover { background-color: #ecf5ff; color: #409eff; border-color: #c6e2ff; }
            QPushButton[default="true"] {
                background-color: #f56c6c; color: #ffffff;
                border-color: #f56c6c;
            }
            QPushButton[default="true"]:hover {
                background-color: #ff8f8f; border-color: #ff8f8f;
            }
        """)
        msg.exec()
        return msg.clickedButton() == ok_btn

    def _on_auto_buy_toggle(self, acc_id, market, current_value):
        """点击自动买入开关按钮。"""
        if current_value in (1, 3):
            new_value = 2
            open_val = 0
        else:
            new_value = 3
            open_val = 1

        market_name = "上海" if market == 1 else "深圳"
        name = self._last_accounts.get(acc_id, f"账号{acc_id}")

        # 二次确认
        if not self._confirm_auto_buy(name, market_name, bool(open_val)):
            return

        self._auto_buy_states[(acc_id, market)] = new_value

        # 同步写入 Redis 并发送指令
        try:
            _buy_task.toggle_auto_buy(acc_id, market, open_val)
        except Exception as e:
            print(f"[BuyPanel] toggle_auto_buy 失败，回退到直接发送: {e}")
            _send_ctrl({
                "account_id": acc_id,
                "strategy": 1,
                "type": 10,
                "auto": 1,
                "open": open_val,
                "market": market,
            })

        print(f"[BuyPanel] 账户 {acc_id} {market_name} 自动买入 -> {'开启' if open_val else '关闭'}")
        self._refresh_auto_buy_table()

    @staticmethod
    def _wrap_widget(widget):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.addWidget(widget)
        return w

    def set_account_ids(self, account_ids: list):
        """外部传入当前用户可见账户列表后刷新。"""
        self._account_ids = account_ids
        self._refresh_auto_buy_table()

    def daily_reset(self):
        self._auto_buy_states.clear()
        self._refresh_auto_buy_table()

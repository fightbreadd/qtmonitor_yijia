from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QHeaderView
)
from PyQt6.QtCore import Qt, QTimer
from data.ctrl import send as _send_ctrl


class BuyPanel(QWidget):
    """左侧买入界面面板。

    包含 5 个子模块：
    1. 自动买入管理 —— 账户级自动买入总开关（已实现）。
    2. 股票类型管理 —— 预留。
    3. 打板策略 —— 预留。
    4. 手动买入 —— 预留。
    5. 资金划转 —— 预留。
    """

    TABS = [
        ("auto_buy", "自动买入管理"),
        ("stock_type", "股票类型管理"),
        ("board_strategy", "打板策略"),
        ("manual_buy", "手动买入"),
        ("fund_transfer", "资金划转"),
    ]

    def __init__(self, parent=None, account_ids=None):
        super().__init__(parent)
        self.setObjectName("buyPanel")
        self._active_key = "auto_buy"
        self._buttons = {}
        self._pages = {}
        self._account_ids = account_ids or []
        self._auto_buy_states = {}  # (acc_id, market) -> value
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

        self._auto_buy_table = QTableWidget(0, 4)
        self._auto_buy_table.setObjectName("buyAutoBuyTable")
        self._auto_buy_table.setHorizontalHeaderLabels(["账号", "市场", "状态", "操作"])
        self._auto_buy_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._auto_buy_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._auto_buy_table.setAlternatingRowColors(True)
        self._auto_buy_table.verticalHeader().setVisible(False)
        self._auto_buy_table.horizontalHeader().setStretchLastSection(True)
        self._auto_buy_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        lay.addWidget(self._auto_buy_table, 1)

        hint = QLabel("提示：key 不存在时默认开启自动买入；点击按钮切换 SH/SZ{acc_id}StopBuy 状态。")
        hint.setObjectName("buyHintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        return w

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

    def _refresh_auto_buy_table(self):
        """刷新自动买入状态表格（当前为示例数据，后续接入 data/buy_task.py）。"""
        # TODO: 替换为 data.buy_task.get_auto_buy_status(self._account_ids)
        rows = []
        for acc_id in self._account_ids:
            for market, name in ((1, "沪市"), (2, "深市")):
                rows.append({
                    "acc_id": acc_id,
                    "market": market,
                    "market_name": name,
                    "value": self._auto_buy_states.get((acc_id, market), 1),
                })
        if not rows:
            # 无账号时显示示例行
            rows = [
                {"acc_id": 3, "market": 1, "market_name": "沪市", "value": 1},
                {"acc_id": 3, "market": 2, "market_name": "深市", "value": 2},
            ]

        self._auto_buy_table.setRowCount(0)
        for r, row in enumerate(rows):
            self._auto_buy_table.insertRow(r)
            self._auto_buy_table.setItem(r, 0, QTableWidgetItem(str(row["acc_id"])))
            self._auto_buy_table.setItem(r, 1, QTableWidgetItem(row["market_name"]))

            value = row["value"]
            if value in (1, 3):
                status_text = "开启"
                btn_text = "关闭自动买入"
            elif value == 2:
                status_text = "关闭"
                btn_text = "开启自动买入"
            else:
                status_text = "未知"
                btn_text = "重置"

            self._auto_buy_table.setItem(r, 2, QTableWidgetItem(status_text))

            btn = QPushButton(btn_text)
            btn.setObjectName("buyToggleBtn")
            btn.clicked.connect(lambda _, row=row: self._on_auto_buy_toggle(row))
            self._auto_buy_table.setCellWidget(r, 3, self._wrap_widget(btn))

        self._auto_buy_table.resizeColumnsToContents()

    def _on_auto_buy_toggle(self, row: dict):
        """点击自动买入开关按钮。"""
        acc_id = row["acc_id"]
        market = row["market"]
        current_value = row["value"]

        if current_value in (1, 3):
            new_value = 2
            open_val = 0
            btn_text = "开启自动买入"
        else:
            new_value = 3
            open_val = 1
            btn_text = "关闭自动买入"

        self._auto_buy_states[(acc_id, market)] = new_value

        # 发送指令到 C++ 后端
        _send_ctrl({
            "account_id": acc_id,
            "strategy": 1,
            "type": 10,
            "auto": 1,
            "open": open_val,
            "market": market,
        })

        # TODO: 调用 data.buy_task.toggle_auto_buy(acc_id, market, open_val)
        print(f"[BuyPanel] 账户 {acc_id} {'沪市' if market == 1 else '深市'} 自动买入 -> {btn_text} (value={new_value})")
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

import re
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QFrame)
from PyQt6.QtCore import Qt
from .order_matrix import OrderMatrix
from data.ctrl import send as _send_ctrl, set_status as _set_status

_USER_COLORS = [
    "#c0392b",  # 红
    "#8e44ad",  # 紫
    "#2980b9",  # 蓝
    "#27ae60",  # 绿
    "#d35400",  # 橙
]

_BADGE_DEFAULT = "background:#253a50; color:#b0c4d8; border-radius:3px; padding:1px 6px; font-size:11px;"
_BADGE_ACTIVE  = "background:{color}; color:#ffffff; border-radius:3px; padding:1px 6px; font-size:11px; font-weight:bold;"


class StockCard(QWidget):
    """单个股票撤单卡片"""

    def __init__(self, code: str, data: dict, parent=None):
        super().__init__(parent)
        self.code = code
        self.data = data
        self.setObjectName("stockCard")
        self._matrix         = None
        self._qx_list        = []
        self._snap_list      = []
        self._usr_vols       = set()
        self._usr_vols_detail = {}
        self._usr_badge_map  = {}   # {name: QLabel}
        self._badge_layout   = None
        self._ever_matched   = set()
        self._holo_dlg       = None
        self._btn_params     = None
        self._acc_ids        = []
        self._build()

    # ── 高亮计算 ───────────────────────────────────────────────────────────

    def _color_map(self) -> dict:
        """用户名 → 颜色，按插入顺序"""
        return {name: _USER_COLORS[idx % len(_USER_COLORS)]
                for idx, name in enumerate(self._usr_vols_detail)}

    def _build_highlight_map(self, vol_list: list) -> dict:  # 把用户挂单手数映射到五十档格子索引，相同手数则高亮对应格
        """返回 {grid_index: color_hex}"""
        if not self._usr_vols_detail:
            return {}
        cm = self._color_map()
        result = {}
        for i, v in enumerate(vol_list[:50]):
            try:
                hand = int(float(v))
            except (ValueError, TypeError):
                continue
            for name, vols in self._usr_vols_detail.items():
                if hand in vols:
                    result[i] = cm[name]
                    break
        return result

    def _matched_users(self, highlight_map: dict) -> set:
        """从 highlight_map 的颜色反推哪些用户有匹配"""
        cm = self._color_map()
        active_colors = set(highlight_map.values())
        return {name for name, color in cm.items() if color in active_colors}

    # ── badge 管理 ─────────────────────────────────────────────────────────

    def _rebuild_usr_badges(self):
        """根据 _usr_vols_detail 重建用户 badge（调用前先设好 _usr_vols_detail）"""
        if self._badge_layout is None:
            return
        # 清空旧 badge
        while self._badge_layout.count():
            item = self._badge_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._usr_badge_map.clear()
        self._ever_matched.clear()

        if not self._usr_vols_detail:
            no_usr = QLabel("无用户数据")
            no_usr.setStyleSheet("color:#546e7a; font-size:11px; font-style:italic;")
            self._badge_layout.addWidget(no_usr)
            return

        cm = self._color_map()
        for name, vols in self._usr_vols_detail.items():
            vol_str = ','.join(str(v) for v in vols)
            lbl = QLabel(f"{name}:[{vol_str}]")
            lbl.setStyleSheet(_BADGE_DEFAULT)
            self._badge_layout.addWidget(lbl)
            self._usr_badge_map[name] = lbl

    def _refresh_badge_colors(self, matched: set):  # 累积高亮：触发后持续着色，不因数据延迟而闪烁；_rebuild 时才全部重置
        self._ever_matched |= matched
        cm = self._color_map()
        for name, lbl in self._usr_badge_map.items():
            if name in self._ever_matched:
                lbl.setStyleSheet(_BADGE_ACTIVE.format(color=cm[name]))
            else:
                lbl.setStyleSheet(_BADGE_DEFAULT)

    def _apply_highlight(self, vol_list: list):
        """计算高亮并同步刷新格子 + badge"""
        hmap = self._build_highlight_map(vol_list)
        self._matrix.load(vol_list, hmap)
        self._refresh_badge_colors(self._matched_users(hmap))

    # ── UI 构建 ────────────────────────────────────────────────────────────

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 4)
        root.setSpacing(0)

        # ── 卡片头部 ──────────────────────────────────────────
        header = QWidget()
        header.setObjectName("stockCardHeader")
        hlay = QHBoxLayout(header)
        hlay.setContentsMargins(8, 4, 8, 4)
        hlay.setSpacing(6)

        name_label = QLabel(f"{self.data['name']}  {self.code}")
        name_label.setObjectName("stockCodeLabel")

        uplimit_label = QLabel(f"涨停 {self.data['uplimit']:.2f}")
        uplimit_label.setObjectName("uplimitLabel")

        remain_label = QLabel(f"剩手: {self.data['remain']}")
        remain_label.setObjectName("remainLabel")
        self._remain_label = remain_label

        # 撤单策略默认开启（可撤），按钮显示"关闭撤单"
        _init_off = False
        btn_cancel_off = QPushButton("开启撤单" if _init_off else "关闭撤单")
        btn_cancel_off.setObjectName("btnCancelOn" if _init_off else "btnCancelOff")
        btn_cancel_off.setFixedHeight(24)
        self._bind_cancel_toggle(btn_cancel_off)

        btn_holo = QPushButton("全息")
        btn_holo.setObjectName("btnHologram")
        btn_holo.setFixedHeight(24)
        btn_holo.clicked.connect(self._open_hologram)

        # 策略参数：仅当该股存在打板策略运行中任务时显示（对齐 Web 终端 §4.9.1）
        btn_params = QPushButton("策略参数")
        btn_params.setObjectName("btnTaskParams")
        btn_params.setFixedHeight(24)
        btn_params.setVisible(False)
        btn_params.clicked.connect(self._open_task_params)
        self._btn_params = btn_params

        btn_cancel = QPushButton("撤单")
        btn_cancel.setObjectName("btnCancel")
        btn_cancel.setFixedHeight(24)
        self._bind_cancel_btn(btn_cancel)


        hlay.addWidget(name_label)
        hlay.addWidget(uplimit_label)
        hlay.addStretch()
        hlay.addWidget(remain_label)
        hlay.addWidget(btn_cancel_off)
        hlay.addWidget(btn_holo)
        hlay.addWidget(btn_params)
        hlay.addWidget(btn_cancel)

        # ── 股票统计行 ─────────────────────────────────────────
        stats = QWidget()
        stats.setStyleSheet("background-color:#1a2e40; padding:2px 8px;")
        slay = QHBoxLayout(stats)
        slay.setContentsMargins(8, 2, 8, 2)
        slay.setSpacing(20)
        amt_str = "- 万" if not self.data['buy_ord_amount'] else f"{self.data['buy_ord_amount']:.0f} 万"
        thr_str = "- 万" if not self.data['threshold']     else f"{self.data['threshold']:.0f} 万"
        for text in [
            f"股票类型: {self.data['stock_type']}",
            f"买入订单数量: {self.data['buy_ord_count']}",
            f"买入订单金额: {amt_str}",
            f"阈值: {thr_str}",
        ]:
            lbl = QLabel(text)
            lbl.setObjectName("infoLabel")
            lbl.setStyleSheet("color:#b0c4d8; font-size:12px;")
            slay.addWidget(lbl)
        slay.addStretch()

        # ── 撤单条件标题行 ─────────────────────────────────────
        cond_bar = QWidget()
        cond_bar.setObjectName("cancelCondBar")
        clay = QHBoxLayout(cond_bar)
        clay.setContentsMargins(8, 2, 8, 2)
        cond_title = QLabel("撤单条件")
        cond_title.setObjectName("cancelCondLabel")
        arrow = QLabel("›")
        arrow.setStyleSheet("color:#8aa0b8; font-size:14px;")
        clay.addWidget(cond_title)
        clay.addStretch()
        clay.addWidget(arrow)

        # ── 用户 badge 行 ──────────────────────────────────────
        usr_bar = QWidget()
        usr_bar.setStyleSheet("background-color:#101c26; padding:2px 8px;")
        ulay = QHBoxLayout(usr_bar)
        ulay.setContentsMargins(8, 2, 8, 2)
        ulay.setSpacing(4)

        prefix = QLabel("用户:")
        prefix.setStyleSheet("color:#8aa0b8; font-size:11px;")
        ulay.addWidget(prefix)

        # badge 容器（内嵌 HBoxLayout，方便动态重建）
        badge_w = QWidget()
        badge_w.setStyleSheet("background:transparent;")
        badge_lay = QHBoxLayout(badge_w)
        badge_lay.setContentsMargins(0, 0, 0, 0)
        badge_lay.setSpacing(4)
        self._badge_layout = badge_lay
        ulay.addWidget(badge_w)

        ulay.addStretch()

        fund_lbl = QLabel(f"资金: {self.data['fund']:,.2f}")
        fund_lbl.setObjectName("fundLabel")
        self._fund_lbl = fund_lbl
        ulay.addWidget(fund_lbl)

        # ── 矩阵表格 (五十档) ──────────────────────────────────
        self._usr_vols_detail = self.data.get('usr_vols_detail', {})
        self._usr_vols        = self.data.get('usr_vols', set())
        self._acc_ids = list(self.data.get('acc_ids', []))
        self._rebuild_usr_badges()

        list50 = self.data.get('List50', [])
        self._matrix = OrderMatrix()
        self._apply_highlight(list50) if list50 else self._matrix.load([], {})

        root.addWidget(header)
        root.addWidget(stats)
        root.addWidget(cond_bar)
        root.addWidget(usr_bar)
        root.addWidget(self._matrix)

    # ── 数据更新 slot ──────────────────────────────────────────────────────

    def update_snap(self, vol_list: list):  # 收到五十档截面快照；snap 优先级低于 stream，仅在无 stream 时参与剩手计算
        if not vol_list or vol_list == self._snap_list:
            return
        self._snap_list = list(vol_list)
        if self._matrix:
            self._apply_highlight(vol_list)
        if not self._qx_list:
            self._recalc_remaining()

    def update_stream(self, qx_list: list):  # 收到逐笔成交量列表；比 snap 更细，同时驱动矩阵和剩手计算
        if not qx_list or qx_list == self._qx_list:
            return
        self._qx_list = qx_list
        if self._matrix:
            self._apply_highlight(qx_list[:50])
        self._recalc_remaining()

    def update_remaining(self, remaining: int):
        if self._remain_label:
            self._remain_label.setText(f"剩手: {remaining}")
        # 资金栏不再显示剩手

    def update_cancelable_data(self, data: dict):  # CancelWorker 每 2s 推送；重建用户 badge 并重算高亮，与最新订单保持同步
        self._usr_vols        = data.get('usr_vols', set())
        self._usr_vols_detail = data.get('usr_vols_detail', {})
        if 'acc_ids' in data:
            self._acc_ids = list(data['acc_ids'])
        self._rebuild_usr_badges()

        self._recalc_remaining()
        vol_list = (self._qx_list[:50] if self._qx_list
                    else self._snap_list[:50] if self._snap_list
                    else None)
        if vol_list:
            self._apply_highlight(vol_list)

        fund   = data.get('fund', 0)
        remain = data.get('remain', 0)
        if self._fund_lbl:
            self._fund_lbl.setText(f"资金: {fund:,.2f}")

        self._refresh_params_btn()

    def _recalc_remaining(self):  # 剩手 = 用户挂单首档位置之前所有档的量能之和（衡量需消化的量）
        qx = self._qx_list if self._qx_list else self._snap_list
        if not qx:
            return
        if not self._usr_vols:
            remaining = 0
        else:
            first = -1
            for i, v in enumerate(qx):
                try:
                    if int(float(v)) in self._usr_vols:
                        first = i
                        break
                except (ValueError, TypeError):
                    continue
            target = qx[:first] if first != -1 else qx
            remaining = sum(int(float(v)) for v in target if v not in (None, ''))
        self.update_remaining(remaining)

    def _open_hologram(self):
        from widgets.hologram_dialog import HologramDialog
        if self._holo_dlg and self._holo_dlg.isVisible():
            self._holo_dlg.close()
            return
        self._holo_dlg = HologramDialog(self, self.window())
        self._holo_dlg.show()

    def _refresh_params_btn(self):  # 有打板策略运行中任务时才显示“策略参数”按钮
        if self._btn_params is None:
            return
        from data import board_strategy as bs
        bare_code = self.code[2:] if len(self.code) > 2 else self.code
        self._btn_params.setVisible(bs.get_running_task(bare_code) is not None)

    def _open_task_params(self):
        from PyQt6.QtWidgets import QMessageBox
        from data import board_strategy as bs
        bare_code = self.code[2:] if len(self.code) > 2 else self.code
        task = bs.get_running_task(bare_code)
        if not task:
            QMessageBox.information(self.window(), "提示", "该股票没有运行中的打板策略任务")
            return
        _, task_id, params = task
        from widgets.task_params_dialog import TaskParamsDialog
        dlg = TaskParamsDialog(bare_code, task_id, params, self.window())
        dlg.exec()

    def _bind_cancel_btn(self, btn):
        bare_code = self.code[2:] if len(self.code) > 2 else self.code

        def on_click():
            from PyQt6.QtWidgets import QMessageBox
            msg = QMessageBox(self.window())
            msg.setWindowTitle("撤单确认")
            msg.setText(f"确认撤销《{self.data.get('name', bare_code)}》的全部挂单？")
            msg.setIcon(QMessageBox.Icon.Question)
            msg.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
            msg.setDefaultButton(QMessageBox.StandardButton.Ok)
            msg.setStyleSheet("QMessageBox{background-color:white;} QLabel{color:#333;font-size:13px;} QPushButton{background:#f0f0f0;color:#333;border:1px solid #bbb;border-radius:3px;padding:4px 16px;min-width:60px;} QPushButton:hover{background:#e0e0e0;} QPushButton:default{background:#1565c0;color:white;border:none;} QPushButton:default:hover{background:#0d47a1;}")
            if msg.exec() == QMessageBox.StandardButton.Ok:
                if self._acc_ids:
                    for aid in self._acc_ids:
                        _send_ctrl({'acc_id': aid, 'code': bare_code, 'strategy': 3, 'cancel_type': 2, 'auto': 0, 'open': 1})
                else:
                    _send_ctrl({'code': bare_code, 'strategy': 3, 'cancel_type': 2, 'auto': 0, 'open': 1})

        btn.clicked.connect(on_click)

    def _bind_cancel_toggle(self, btn):  # 开启/关闭撤单策略，strategy="Cancel_Order" 写到 Redis
        bare_code = self.code[2:] if len(self.code) > 2 else self.code

        def on_click():
            closing = btn.text() == "关闭撤单"
            open_val = 0 if closing else 1
            _send_ctrl({'code': bare_code, 'strategy': 3, 'cancel_type': 3, 'auto': 1, 'open': open_val})
            # ── 写入撤单状态表 ──────────────────────────────────────
            _set_status(
                code=bare_code,
                status=0 if closing else 1,
                strategy="Cancel_Order",
                cancel_type=3,
                action_type='toggle',
                source='cancel_panel'
            )
            # ───────────────────────────────────────────────────────
            if closing:
                btn.setText("开启撤单")
                btn.setObjectName("btnCancelOn")
            else:
                btn.setText("关闭撤单")
                btn.setObjectName("btnCancelOff")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        btn.clicked.connect(on_click)

"""打板策略参数编辑对话框（撤单卡片"策略参数"按钮弹出）。

展示并编辑 stg_task:{task_id} 中的六组撤单参数，保存后通过
board_strategy.update_task_params 推送 strategy=4, type=1 指令通知下游。
对齐 Web 终端 §4.9.1。
"""

from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QPushButton, QLineEdit, QCheckBox,
                             QMessageBox)
from PyQt6.QtCore import Qt

from data import board_strategy as bs
from widgets.board_strategy_panel import (_EDIT_STYLE, _LBL_STYLE, _ENA_STYLE,
                                          _PARAM_ROWS, _num)


class TaskParamsDialog(QDialog):
    """单个 task_id 的撤单参数编辑弹窗。"""

    def __init__(self, code: str, task_id: int, params: dict, parent=None):
        super().__init__(parent)
        self.code = code
        self.task_id = task_id
        self.setWindowTitle(f"策略参数 - {code} (任务 {task_id})")
        self.setModal(True)
        self.setStyleSheet("QDialog{background:#101c26;}")
        self._fields = {}   # 参数名 -> QLineEdit
        self._enables = {}  # 参数名 -> QCheckBox
        self._build(params)

    def _build(self, params: dict):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        title = QLabel(f"撤单参数（任务 {self.task_id}）")
        title.setStyleSheet("color:#e0e8f0; font-size:13px; font-weight:bold;")
        root.addWidget(title)

        grid = QGridLayout()
        grid.setSpacing(4)
        for r, (row_title, ena_key, fields) in enumerate(_PARAM_ROWS):
            cb = QCheckBox(row_title)
            cb.setStyleSheet(_ENA_STYLE)
            cb.setChecked(bool(params.get(ena_key, 0)))
            grid.addWidget(cb, r, 0)
            self._enables[ena_key] = cb
            col = 1
            for fname, unit, width in fields:
                edit = QLineEdit(str(params.get(fname, "")))
                edit.setStyleSheet(_EDIT_STYLE)
                edit.setFixedWidth(width)
                edit.setFixedHeight(22)
                grid.addWidget(edit, r, col)
                col += 1
                self._fields[fname] = edit
                if unit:
                    u = QLabel(unit)
                    u.setStyleSheet(_LBL_STYLE)
                    grid.addWidget(u, r, col)
                    col += 1
        root.addLayout(grid)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("取消")
        btn_cancel.setFixedSize(64, 26)
        btn_cancel.setStyleSheet(
            "QPushButton{background:#546e7a;color:#fff;border:none;border-radius:3px;}")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("保存")
        btn_save.setFixedSize(64, 26)
        btn_save.setStyleSheet(
            "QPushButton{background:#1565c0;color:#fff;border:none;border-radius:3px;}")
        btn_save.clicked.connect(self._on_save)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        root.addLayout(btns)

    def _collect(self) -> dict:
        params = {}
        for key, cb in self._enables.items():
            params[key] = 1 if cb.isChecked() else 0
        for key, edit in self._fields.items():
            params[key] = _num(edit.text())
        return params

    def _on_save(self):
        params = self._collect()
        msg = QMessageBox(self)
        msg.setWindowTitle("保存确认")
        msg.setText(f"确认修改 {self.code}（任务 {self.task_id}）的撤单参数？")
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
            bs.update_task_params(self.code, self.task_id, params)
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return
        self.accept()

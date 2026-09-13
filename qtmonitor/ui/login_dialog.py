"""WS 登录对话框：启动时弹出，支持 用户名密码 / 手机号验证码 两种登录方式。"""

import re
import threading

from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QLineEdit, QStackedWidget,
                             QWidget)
from PyQt6.QtCore import Qt, QTimer, QObject, pyqtSignal

_PHONE_RE = re.compile(r'^1[3-9]\d{9}$')
_COUNTDOWN = 60  # 获取验证码按钮冷却秒数（与服务端重发冷却一致）


class _CodeSentBridge(QObject):
    """把后台线程的验证码发送结果安全地转发到 UI 线程。"""
    result = pyqtSignal(bool, str)


class LoginDialog(QDialog):
    """登录弹窗；exec() 返回 Accepted 后用 credentials() 取登录信息。

    ws 为可选的 WSClient；提供时显示「验证码登录」页，
    ensure_connected 为可选回调（发送验证码前确保 WS 已连接）。
    """

    def __init__(self, error: str = None, parent=None, ws=None,
                 ensure_connected=None):
        super().__init__(parent)
        self.setWindowTitle("登录 qtmonitor")
        self.setModal(True)
        self.setFixedWidth(340)
        self.setStyleSheet("QDialog{background:#101c26;}")
        self._ws = ws
        self._ensure_connected = ensure_connected
        self._mode = 'password'
        self._countdown_left = 0
        self._bridge = _CodeSentBridge(self)
        self._bridge.result.connect(self._on_code_sent)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._build(error)

    def _build(self, error):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        title = QLabel("登录")
        title.setStyleSheet("color:#e0e8f0; font-size:15px; font-weight:bold;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_password_page())
        if self._ws is not None:
            self._stack.addWidget(self._build_sms_page())
            root.addLayout(self._build_mode_switch())
        root.addWidget(self._stack)

        self._err = QLabel(error or "")
        self._err.setStyleSheet("color:#ff6b6b; font-size:12px;")
        self._err.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._err.setVisible(bool(error))
        root.addWidget(self._err)

        self._hint = QLabel("")
        self._hint.setStyleSheet("color:#7fd08c; font-size:12px;")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setVisible(False)
        root.addWidget(self._hint)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        ok = QPushButton("登录")
        ok.setFixedHeight(30)
        ok.setDefault(True)
        ok.clicked.connect(self._on_ok)
        cancel = QPushButton("取消")
        cancel.setFixedHeight(30)
        cancel.clicked.connect(self.reject)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        root.addLayout(btns)

        self._pwd.returnPressed.connect(self._on_ok)
        if self._ws is not None:
            self._code.returnPressed.connect(self._on_ok)

    # ── 页面构建 ────────────────────────────────────────────

    def _build_password_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self._user = QLineEdit()
        self._user.setPlaceholderText("用户名")
        self._user.setFixedHeight(30)
        lay.addWidget(self._user)
        self._pwd = QLineEdit()
        self._pwd.setPlaceholderText("密码")
        self._pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self._pwd.setFixedHeight(30)
        lay.addWidget(self._pwd)
        return page

    def _build_sms_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self._phone = QLineEdit()
        self._phone.setPlaceholderText("手机号")
        self._phone.setFixedHeight(30)
        lay.addWidget(self._phone)
        row = QHBoxLayout()
        row.setSpacing(8)
        self._code = QLineEdit()
        self._code.setPlaceholderText("验证码")
        self._code.setFixedHeight(30)
        row.addWidget(self._code, 1)
        self._send_btn = QPushButton("获取验证码")
        self._send_btn.setFixedHeight(30)
        self._send_btn.setFixedWidth(100)
        self._send_btn.clicked.connect(self._on_send_code)
        row.addWidget(self._send_btn)
        lay.addLayout(row)
        return page

    def _build_mode_switch(self):
        row = QHBoxLayout()
        row.setSpacing(8)
        self._tab_pwd = QPushButton("密码登录")
        self._tab_sms = QPushButton("验证码登录")
        for btn in (self._tab_pwd, self._tab_sms):
            btn.setCheckable(True)
            btn.setFixedHeight(26)
            row.addWidget(btn)
        self._tab_pwd.setChecked(True)
        self._tab_pwd.clicked.connect(lambda: self._switch_mode('password'))
        self._tab_sms.clicked.connect(lambda: self._switch_mode('sms'))
        self._refresh_tabs()
        return row

    # ── 模式切换 ────────────────────────────────────────────

    def _switch_mode(self, mode):
        self._mode = mode
        self._stack.setCurrentIndex(0 if mode == 'password' else 1)
        self._tab_pwd.setChecked(mode == 'password')
        self._tab_sms.setChecked(mode == 'sms')
        self._refresh_tabs()
        self._show_error("")

    def _refresh_tabs(self):
        on = "background:#2f81f7; color:#fff; border:none; border-radius:4px;"
        off = "background:#1c2a38; color:#9db2c5; border:none; border-radius:4px;"
        self._tab_pwd.setStyleSheet(on if self._mode == 'password' else off)
        self._tab_sms.setStyleSheet(on if self._mode == 'sms' else off)

    # ── 获取验证码 ──────────────────────────────────────────

    def _on_send_code(self):
        phone = self._phone.text().strip()
        if not _PHONE_RE.match(phone):
            self._show_error("请输入正确的手机号")
            return
        self._show_error("")
        self._send_btn.setEnabled(False)
        self._send_btn.setText("发送中...")

        def _work():
            try:
                if self._ensure_connected and not self._ensure_connected():
                    self._bridge.result.emit(False, "无法连接服务端")
                    return
                self._ws.send_sms_code(phone)
                ok, err = self._ws.wait_for_code_sent(timeout=8)
                self._bridge.result.emit(ok, err or "")
            except Exception as e:
                self._bridge.result.emit(False, str(e))

        threading.Thread(target=_work, daemon=True).start()

    def _on_code_sent(self, ok, err):
        if ok:
            self._hint.setText("验证码已发送，5 分钟内有效")
            self._hint.setVisible(True)
            self._countdown_left = _COUNTDOWN
            self._send_btn.setText(f"{self._countdown_left}s")
            self._timer.start()
        else:
            self._show_error(err or "验证码发送失败")
            self._send_btn.setEnabled(True)
            self._send_btn.setText("获取验证码")

    def _tick(self):
        self._countdown_left -= 1
        if self._countdown_left <= 0:
            self._timer.stop()
            self._send_btn.setEnabled(True)
            self._send_btn.setText("获取验证码")
        else:
            self._send_btn.setText(f"{self._countdown_left}s")

    # ── 登录提交 ────────────────────────────────────────────

    def _show_error(self, text):
        self._err.setText(text)
        self._err.setVisible(bool(text))

    def _on_ok(self):
        if self._mode == 'password':
            if not self._user.text().strip():
                self._show_error("请输入用户名")
                return
        else:
            if not _PHONE_RE.match(self._phone.text().strip()):
                self._show_error("请输入正确的手机号")
                return
            if not self._code.text().strip():
                self._show_error("请输入验证码")
                return
        self.accept()

    def credentials(self):
        """返回 (mode, account, secret)。

        mode='password' 时为 (用户名, 密码)；mode='sms' 时为 (手机号, 验证码)。
        """
        if self._mode == 'sms':
            return 'sms', self._phone.text().strip(), self._code.text().strip()
        return 'password', self._user.text().strip(), self._pwd.text()

from PyQt6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
                             QLabel, QPushButton, QSplitter, QApplication)
from PyQt6.QtCore import Qt, QPoint, QTimer
from PyQt6.QtGui import QFont
from ui.left_panel import LeftPanel
from ui.right_panel import RightPanel
from datetime import datetime, timedelta


class MainWindow(QMainWindow):
    def __init__(self, user_info, ord_msg_inline, trade_hold, past_hold,
                 usr_asset, buy_ordin, sell_ordin, sell_stock,
                 ws_client=None):
        super().__init__()
        self.setWindowTitle("YJ测试")
        self.resize(1380, 860)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self._drag_pos = None
        self._manual_max = False      # Xvfb 无窗口管理器，最大化需手动实现
        self._normal_geo = None

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = self._build_title_bar()
        root.addWidget(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(6)

        self._left = LeftPanel(user_info, ord_msg_inline, ws_client=ws_client)
        self._right = RightPanel(trade_hold, past_hold, usr_asset,
                                 buy_ordin, sell_ordin, sell_stock,
                                 ws_client=ws_client)

        splitter.addWidget(self._left)
        splitter.addWidget(self._right)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)

        root.addWidget(splitter, 1)

        self._schedule_daily_reset()

    def _schedule_daily_reset(self):
        now = datetime.now()
        next_run = now.replace(hour=8, minute=0, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        ms = int((next_run - now).total_seconds() * 1000)
        QTimer.singleShot(ms, self._do_daily_reset)
        print(f'[daily_reset] 已调度，下次执行: {next_run.strftime("%Y-%m-%d %H:%M:%S")}')

    def _do_daily_reset(self):
        print('[daily_reset] 开始执行每日初始化...')
        from data.ctrl import daily_reset_redis
        from data.live_data import daily_reset_cache
        daily_reset_redis()
        daily_reset_cache()
        self._left.daily_reset()
        self._right.daily_reset()
        self._refresh_ui()
        print('[daily_reset] 每日初始化完成')
        self._schedule_daily_reset()

    def _refresh_ui(self):
        self._left.manual_refresh()
        self._right.manual_refresh()

    def closeEvent(self, event):
        for attr in ('_stream_worker', '_cancel_worker'):
            w = getattr(self._left, attr, None)
            if w and w.isRunning():
                w.requestInterruption()
                w.wait(3000)
        w = getattr(self._right, '_worker', None)
        if w and w.isRunning():
            w.requestInterruption()
            w.wait(3000)
        event.accept()

    def _open_settings(self):
        from widgets.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self)
        dlg.settings_saved.connect(
            lambda s: self._right._sell_panel.refresh_strategies(s.get("strategies", [])))
        dlg.exec()

    def _build_title_bar(self):
        bar = QWidget()
        bar.setObjectName("titleBar")
        bar.setFixedHeight(40)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 0, 4, 0)
        lay.setSpacing(6)

        title = QLabel("YJ测试")
        title.setObjectName("titleLabel")

        btn_settings = QPushButton("⚙")
        btn_settings.setObjectName("titleBtn")
        btn_settings.setFixedSize(32, 32)
        btn_settings.setToolTip("交易默认设置")

        btn_user = QPushButton("👤")
        btn_user.setObjectName("titleBtn")
        btn_user.setFixedSize(32, 32)

        lay.addWidget(title)
        lay.addWidget(btn_settings)
        lay.addWidget(btn_user)
        lay.addStretch()

        btn_min = QPushButton("─")
        btn_min.setObjectName("minBtn")
        btn_min.setFixedSize(40, 32)
        btn_min.clicked.connect(self.showMinimized)

        btn_max = QPushButton("□")
        btn_max.setObjectName("maxBtn")
        btn_max.setFixedSize(40, 32)
        btn_max.clicked.connect(self._toggle_max)

        btn_close = QPushButton("✕")
        btn_close.setObjectName("closeBtn")
        btn_close.setFixedSize(40, 32)
        btn_close.clicked.connect(QApplication.instance().quit)

        lay.addWidget(btn_min)
        lay.addWidget(btn_max)
        lay.addWidget(btn_close)

        btn_settings.clicked.connect(self._open_settings)

        bar.mousePressEvent   = self._title_press
        bar.mouseMoveEvent    = self._title_move
        bar.mouseReleaseEvent = self._title_release
        return bar

    def _toggle_max(self):
        # Xvfb 上没有窗口管理器，showMaximized() 无人处理，
        # 改为手动铺满屏幕 / 恢复原尺寸
        if self._manual_max:
            if self._normal_geo is not None:
                self.setGeometry(self._normal_geo)
            self._manual_max = False
        else:
            self._normal_geo = self.geometry()
            self.setGeometry(self.screen().geometry())
            self._manual_max = True

    def _title_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def _title_move(self, event):
        if self._drag_pos and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def _title_release(self, event):
        self._drag_pos = None

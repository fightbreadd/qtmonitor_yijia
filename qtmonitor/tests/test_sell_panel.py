import os
import sys
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication(sys.argv)

# Mock data.ctrl before importing SellPanel
mock_ctrl = MagicMock()
mock_ctrl.send = MagicMock()
mock_ctrl.set_status = MagicMock()
mock_ctrl.get_status = MagicMock(return_value=None)
sys.modules['data.ctrl'] = mock_ctrl

from widgets.sell_panel import SellPanel


class TestSellPanel(unittest.TestCase):
    def setUp(self):
        self.panel = SellPanel(
            sell_stock={"name": "测试股", "code": "000001", "uplimit": 10.0, "downlimit": 9.0, "current": 9.5},
            past_hold=[]
        )
        self.panel._strategies = [
            {"type": "定时定量", "param1": 2000, "param2": 3000},
            {"type": "定时定比例卖出", "param1": 50, "param2": 3000},
        ]
        self.panel._strategy_combo.blockSignals(True)
        self.panel._strategy_combo.clear()
        for i, st in enumerate(self.panel._strategies):
            self.panel._strategy_combo.addItem(f"{i+1}. {st['type']}")
        self.panel._strategy_combo.blockSignals(False)

    def test_get_target_accounts(self):
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
            {"acc_id": 3, "usr": "账户C（3）", "code": "000002", "curvol": 1000, "sellable": 1000},
        ]
        accounts = self.panel._get_target_accounts("000001")
        self.assertEqual(accounts, {1: "账户A", 2: "账户B"})

        self.panel._select_sell_user("账户A")
        accounts = self.panel._get_target_accounts("000001")
        self.assertEqual(accounts, {1: "账户A"})

    def test_apply_button_state_all_active(self):
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        self.panel._current_sell_code = "000001"
        self.panel._auto_sell_accounts = {1: "账户A", 2: "账户B"}
        self.panel._apply_button_state()
        self.assertEqual(self.panel._btn_auto.text(), "停止")

    def test_apply_button_state_partial_active(self):
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        self.panel._current_sell_code = "000001"
        self.panel._auto_sell_accounts = {1: "账户A"}
        self.panel._apply_button_state()
        self.assertEqual(self.panel._btn_auto.text(), "自动卖")

    def test_update_auto_sell_hint(self):
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        self.panel._current_sell_code = "000001"
        self.panel._auto_sell_accounts = {1: "账户A"}
        self.panel._update_auto_sell_hint()
        self.assertFalse(self.panel._auto_sell_hint.isHidden())
        self.assertIn("账户A", self.panel._auto_sell_hint.text())

    def test_read_redis_active_accounts(self):
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        mock_ctrl.get_status.return_value = {
            'code': '000001',
            'op_type': 'Manual_Sell',
            'status': 1,
            'accounts': {'账户A': 1, '账户B': 0}
        }
        active = self.panel._read_redis_active_accounts("000001")
        self.assertEqual(active, {1})

    @patch('widgets.sell_panel.QMessageBox')
    def test_on_auto_sell_start_all(self, mock_msg):
        """全部未运行时，启动所有目标账户。"""
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        self.panel._current_sell_code = "000001"
        self.panel._selected_sell_user = None
        self.panel._auto_sell_accounts = {}
        mock_ctrl.send.reset_mock()
        mock_ctrl.set_status.reset_mock()
        self.panel._confirm_sell = lambda desc: True
        self.panel._on_auto_sell()
        self.assertEqual(self.panel._btn_auto.text(), "停止")
        self.assertEqual(len(mock_ctrl.send.call_args_list), 2)
        self.assertEqual(self.panel._auto_sell_accounts, {1: "账户A", 2: "账户B"})

    @patch('widgets.sell_panel.QMessageBox')
    def test_on_auto_sell_partial_skip(self, mock_msg):
        """部分已运行时，只启动未运行账户。"""
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        self.panel._current_sell_code = "000001"
        self.panel._selected_sell_user = None
        self.panel._auto_sell_accounts = {1: "账户A"}
        mock_ctrl.send.reset_mock()
        mock_ctrl.set_status.reset_mock()
        confirmed = {"desc": None}
        def _confirm(desc):
            confirmed["desc"] = desc
            return True
        self.panel._confirm_sell = _confirm
        self.panel._on_auto_sell()
        self.assertIn("账户A", confirmed["desc"])
        self.assertIn("账户B", confirmed["desc"])
        self.assertEqual(len(mock_ctrl.send.call_args_list), 1)
        sent_account = mock_ctrl.send.call_args[0][0].get("account_id")
        self.assertEqual(sent_account, 2)
        self.assertEqual(self.panel._auto_sell_accounts, {1: "账户A", 2: "账户B"})

    @patch('widgets.sell_panel.QMessageBox')
    def test_on_auto_sell_stop(self, mock_msg):
        """全部已运行时，停止所有目标账户。"""
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 1000, "sellable": 1000},
            {"acc_id": 2, "usr": "账户B（2）", "code": "000001", "curvol": 2000, "sellable": 2000},
        ]
        self.panel._current_sell_code = "000001"
        self.panel._selected_sell_user = None
        self.panel._auto_sell_accounts = {1: "账户A", 2: "账户B"}
        self.panel._auto_sell_active = True
        mock_ctrl.send.reset_mock()
        mock_ctrl.set_status.reset_mock()
        self.panel._on_auto_sell()
        self.assertEqual(self.panel._btn_auto.text(), "自动卖")
        self.assertEqual(len(mock_ctrl.send.call_args_list), 2)
        self.assertEqual(self.panel._auto_sell_accounts, {})

    @patch('widgets.sell_panel.QMessageBox')
    def test_on_auto_sell_no_position(self, mock_msg):
        """无可卖仓位时，不发送指令。"""
        self.panel._past_hold = [
            {"acc_id": 1, "usr": "账户A（1）", "code": "000001", "curvol": 0, "sellable": 0},
        ]
        self.panel._current_sell_code = "000001"
        mock_ctrl.send.reset_mock()
        self.panel._on_auto_sell()
        self.assertEqual(len(mock_ctrl.send.call_args_list), 0)


if __name__ == '__main__':
    unittest.main()

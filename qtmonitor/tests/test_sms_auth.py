"""短信验证码登录（server/sms.py + server/auth.find_user_by_phone）的单元测试。

全 mock，不触碰真实短信服务。
"""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import auth as ws_auth
from server import sms as ws_sms


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """每个测试使用独立的用户库、固定 JWT 密钥、干净的验证码存储。"""
    users_file = tmp_path / 'server_users.json'
    monkeypatch.setattr(ws_auth, '_users_path', lambda: str(users_file))
    monkeypatch.setattr(ws_auth, '_users_cache', None)
    monkeypatch.setattr(ws_auth, '_users_mtime', 0.0)
    monkeypatch.setenv('QTMONITOR_JWT_SECRET', 'test-secret-key')
    monkeypatch.delenv('QTMONITOR_SMS_PROVIDER', raising=False)
    ws_sms._reset_for_test()
    return users_file


def _write_users(users_file, users):
    users_file.write_text(json.dumps({'users': users}), encoding='utf-8')
    os.utime(users_file, (time.time() + 1, time.time() + 1))


PHONE = '13800138000'


# ── 验证码管理 ──────────────────────────────────────────────────

def test_request_code_ok(_isolate):
    ok, err = ws_sms.request_code(PHONE)
    assert ok is True and err is None
    rec = ws_sms._codes[PHONE]
    assert len(rec['code']) == 6 and rec['code'].isdigit()


def test_request_code_invalid_phone(_isolate):
    for bad in ('', '123', '23800138000', '1380013800a', '138001380000'):
        ok, err = ws_sms.request_code(bad)
        assert ok is False
        assert err == '手机号格式不正确'


def test_request_code_resend_cooldown(_isolate):
    assert ws_sms.request_code(PHONE)[0] is True
    ok, err = ws_sms.request_code(PHONE)
    assert ok is False
    assert '频繁' in err
    # 冷却过后可重发
    ws_sms._codes[PHONE]['last_send'] -= ws_sms.RESEND_COOLDOWN
    assert ws_sms.request_code(PHONE)[0] is True


def test_verify_code_ok_and_one_time(_isolate):
    ws_sms.request_code(PHONE)
    code = ws_sms._codes[PHONE]['code']
    assert ws_sms.verify_code(PHONE, code) is True
    # 一次性：验证成功后即作废
    assert ws_sms.verify_code(PHONE, code) is False


def test_verify_code_wrong(_isolate):
    ws_sms.request_code(PHONE)
    code = ws_sms._codes[PHONE]['code']
    wrong = '000000' if code != '000000' else '111111'
    assert ws_sms.verify_code(PHONE, wrong) is False
    assert ws_sms.verify_code(PHONE, code) is True  # 错一次不影响正确码


def test_verify_code_expired(_isolate):
    ws_sms.request_code(PHONE)
    code = ws_sms._codes[PHONE]['code']
    ws_sms._codes[PHONE]['expires'] = time.time() - 1
    assert ws_sms.verify_code(PHONE, code) is False


def test_verify_code_max_attempts(_isolate):
    ws_sms.request_code(PHONE)
    code = ws_sms._codes[PHONE]['code']
    wrong = '000000' if code != '000000' else '111111'
    for _ in range(ws_sms.MAX_ATTEMPTS):
        assert ws_sms.verify_code(PHONE, wrong) is False
    # 超过尝试次数后正确码也作废
    assert ws_sms.verify_code(PHONE, code) is False


def test_verify_code_unknown_phone(_isolate):
    assert ws_sms.verify_code('13900000000', '123456') is False


def test_send_failure_clears_code(_isolate, monkeypatch):
    class _FailSender(ws_sms.BaseSMSSender):
        def send_code(self, phone, code):
            return False, '短信服务不可用'

    monkeypatch.setattr(ws_sms, '_sender', _FailSender())
    ok, err = ws_sms.request_code(PHONE)
    assert ok is False and err == '短信服务不可用'
    assert PHONE not in ws_sms._codes  # 发送失败不留存验证码


# ── 手机号查找用户 ───────────────────────────────────────────────

def test_find_user_by_phone(_isolate):
    _write_users(_isolate, {
        'alice': {'password_hash': 'x', 'accounts': [3, 22], 'phone': PHONE},
        'admin': {'password_hash': 'x', 'accounts': 'all',
                  'phone': '13900139000'},
    })
    username, accounts = ws_auth.find_user_by_phone(PHONE)
    assert username == 'alice'
    assert accounts == {3, 22}
    username, accounts = ws_auth.find_user_by_phone('13900139000')
    assert username == 'admin'
    assert accounts is None  # admin 不过滤


def test_find_user_by_phone_not_found(_isolate):
    _write_users(_isolate, {
        'alice': {'password_hash': 'x', 'accounts': [3]},  # 未绑定手机号
    })
    assert ws_auth.find_user_by_phone(PHONE) == (None, None)
    assert ws_auth.find_user_by_phone('') == (None, None)
    assert ws_auth.find_user_by_phone(None) == (None, None)


# ── 短信服务商选择 ───────────────────────────────────────────────

def test_default_sender_is_log(_isolate, capsys):
    sender = ws_sms.get_sender()
    assert isinstance(sender, ws_sms.LogSMSSender)
    ok, _ = sender.send_code(PHONE, '123456')
    assert ok is True
    assert '123456' in capsys.readouterr().out

"""WS 认证（server/auth.py）与按账户过滤（live_data/data_hub）的单元测试。

全 mock，不触碰真实 Redis/Mongo。
"""
import json
import os
import sys
import time

import bcrypt
import jwt
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import auth as ws_auth
from data.live_data import filter_rows
from server.data_hub import _build_cancel_result, _filter_orders_by_account

_TEST_SECRET = 'test-secret-key'


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """每个测试使用独立的用户库文件与固定 JWT 密钥。"""
    users_file = tmp_path / 'server_users.json'
    monkeypatch.setattr(ws_auth, '_users_path', lambda: str(users_file))
    monkeypatch.setattr(ws_auth, '_users_cache', None)
    monkeypatch.setattr(ws_auth, '_users_mtime', 0.0)
    monkeypatch.setenv('QTMONITOR_JWT_SECRET', _TEST_SECRET)
    return users_file


def _write_users(users_file, users):
    users_file.write_text(json.dumps({'users': users}), encoding='utf-8')
    # mtime 缓存：确保与上一次写入不同
    os.utime(users_file, (time.time() + 1, time.time() + 1))


def _hash(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


# ── 密码校验 ────────────────────────────────────────────────────

def test_verify_password_ok(_isolate):
    _write_users(_isolate, {'alice': {'password_hash': _hash('pw123'),
                                      'accounts': [3, 22]}})
    ok, accounts = ws_auth.verify_password('alice', 'pw123')
    assert ok is True
    assert accounts == {3, 22}


def test_verify_password_admin(_isolate):
    _write_users(_isolate, {'admin': {'password_hash': _hash('root'),
                                      'accounts': 'all'}})
    ok, accounts = ws_auth.verify_password('admin', 'root')
    assert ok is True
    assert accounts is None  # None = 不过滤


def test_verify_password_wrong(_isolate):
    _write_users(_isolate, {'alice': {'password_hash': _hash('pw123'),
                                      'accounts': [3]}})
    assert ws_auth.verify_password('alice', 'bad')[0] is False
    assert ws_auth.verify_password('nobody', 'pw123')[0] is False


def test_verify_password_no_userfile(_isolate):
    assert ws_auth.verify_password('alice', 'pw123')[0] is False


# ── JWT ─────────────────────────────────────────────────────────

def test_token_roundtrip(_isolate):
    token = ws_auth.issue_token('alice', {3, 22})
    username, accounts = ws_auth.verify_token(token)
    assert username == 'alice'
    assert accounts == {3, 22}


def test_token_admin_roundtrip(_isolate):
    token = ws_auth.issue_token('admin', None)
    username, accounts = ws_auth.verify_token(token)
    assert username == 'admin'
    assert accounts is None


def test_token_tampered(_isolate):
    token = ws_auth.issue_token('alice', {3})
    assert ws_auth.verify_token(token + 'x') == (None, None)
    # 用别的密钥签的 token 必须拒绝
    forged = jwt.encode({'sub': 'alice', 'accounts': 'all',
                         'exp': int(time.time()) + 3600},
                        'other-secret', algorithm='HS256')
    assert ws_auth.verify_token(forged) == (None, None)


def test_token_expired(_isolate):
    expired = jwt.encode({'sub': 'alice', 'accounts': [3],
                          'exp': int(time.time()) - 10},
                         _TEST_SECRET, algorithm='HS256')
    assert ws_auth.verify_token(expired) == (None, None)


# ── 指令账户校验（防越权核心）────────────────────────────────────

def test_cmd_allowed_for_owner(_isolate):
    assert ws_auth.accounts_allowed({'account_id': 3, 'code': '002548'}, {3, 22})
    assert ws_auth.accounts_allowed({'acc_id': 22}, {3, 22})          # acc_id 别名
    assert ws_auth.accounts_allowed({'account_ids': [3, 22]}, {3, 22})  # 批量
    assert ws_auth.accounts_allowed({'account_id': '3'}, {3, 22})      # 字符串


def test_cmd_cross_account_rejected(_isolate):
    """账户 A 的连接不能操作账户 B。"""
    assert not ws_auth.accounts_allowed({'account_id': 96}, {3, 22})
    assert not ws_auth.accounts_allowed({'account_ids': [3, 96]}, {3, 22})


def test_cmd_admin_allows_all(_isolate):
    assert ws_auth.accounts_allowed({'account_id': 96}, None)
    assert ws_auth.accounts_allowed({}, None)  # admin 可发无账户指令


def test_cmd_without_account_rejected_for_user(_isolate):
    assert not ws_auth.accounts_allowed({'strategy': 1}, {3, 22})


# ── 数据过滤 ────────────────────────────────────────────────────

def test_filter_rows():
    rows = [{'acc_id': 3, 'code': 'a'}, {'acc_id': 22, 'code': 'b'},
            {'acc_id': 96, 'code': 'c'}]
    assert filter_rows(rows, None) is rows  # admin 原样返回
    filtered = filter_rows(rows, {3, 22})
    assert [r['acc_id'] for r in filtered] == [3, 22]


def _orders_fixture():
    return {
        '002548': [
            {'account_id': 3, 'residual_vol': 1000, 'vol': 1000, 'price': 10.0},
            {'account_id': 96, 'residual_vol': 2000, 'vol': 2000, 'price': 10.0},
        ],
        '600519': [
            {'account_id': 96, 'residual_vol': 500, 'vol': 500, 'price': 9.0},
        ],
    }


def _ctx():
    return {
        'stocks': {'002548': {'market': 2, 'uplimit_pr': 11.0, 'name': '测试A'},
                   '600519': {'market': 1, 'uplimit_pr': 9.9, 'name': '测试B'}},
        'asset_map': {3: {'useable_amt': 100000}, 96: {'useable_amt': 999999}},
        'acct_name': lambda aid: f'账号{aid}',
    }


def test_filter_orders_by_account():
    filtered = _filter_orders_by_account(_orders_fixture(), {3})
    assert set(filtered.keys()) == {'002548'}  # 600519 只有账户96，整体移除
    assert [o['account_id'] for o in filtered['002548']] == [3]


def test_build_cancel_result_no_cross_account_leak(monkeypatch):
    """过滤后重建的视图：usr_label/fund/remain 只含自己账户。"""
    monkeypatch.setattr('data.live_data.get_stream_cache', lambda *a: None)
    monkeypatch.setattr('data.live_data.get_list50', lambda *a: [])

    filtered = _filter_orders_by_account(_orders_fixture(), {3})
    result = _build_cancel_result(filtered, _ctx())
    entry = result['002548']
    assert entry['remain'] == 1000          # 不含账户96的 2000
    assert entry['fund'] == 100000          # 不含账户96的 999999
    assert '账号96' not in entry['usr_label']
    assert entry['acc_ids'] == [3] or set(entry['acc_ids']) == {3}

    full = _build_cancel_result(_orders_fixture(), _ctx())  # admin 全量
    assert full['002548']['remain'] == 3000

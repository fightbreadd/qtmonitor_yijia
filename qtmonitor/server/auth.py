"""WS 登录认证与账户授权（JWT + bcrypt）。

用户库：app_dir()/server_users.json（不入库、不打包），格式：
  {"users": {"admin":    {"password_hash": "$2b$...", "accounts": "all"},
             "client_a": {"password_hash": "$2b$...", "accounts": [3, 22]}}}
  accounts="all" 表示管理员（不做账户过滤，内部以 None 表示）。

JWT：HS256，claims={sub, accounts, exp}，有效期 12 小时。
密钥：环境变量 QTMONITOR_JWT_SECRET 优先；未设置时自动生成随机密钥并
持久化到 app_dir()/.jwt_secret（chmod 600），保证服务端重启后旧 token
仍然有效。
"""

import json
import os
import secrets
import time

import bcrypt
import jwt

from utils.resource_path import app_dir

TOKEN_TTL = 12 * 3600  # token 有效期：12 小时
_ALG = 'HS256'

_users_cache = None
_users_mtime = 0.0


def _users_path() -> str:
    return os.path.join(app_dir(), 'server_users.json')


def _load_users() -> dict:
    """读取用户库（按 mtime 缓存，manage_users.py 修改后自动生效）。"""
    global _users_cache, _users_mtime
    path = _users_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        _users_cache, _users_mtime = {}, 0.0
        return _users_cache
    if _users_cache is None or mtime != _users_mtime:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                _users_cache = json.load(f).get('users') or {}
            _users_mtime = mtime
        except Exception as e:
            print(f'[warn] auth 用户库读取失败: {e}')
            _users_cache = {}
    return _users_cache


def _norm_accounts(accounts):
    """'all'/None -> None（不过滤）；列表 -> int 集合。"""
    if accounts is None or accounts == 'all':
        return None
    return {int(a) for a in accounts}


def verify_password(username: str, password: str):
    """校验用户名密码。返回 (ok, accounts)；accounts 为 None 表示全部账户。"""
    u = _load_users().get(username or '')
    if not u:
        return False, None
    try:
        ok = bcrypt.checkpw((password or '').encode('utf-8'),
                            (u.get('password_hash') or '').encode('utf-8'))
    except Exception:
        return False, None
    if not ok:
        return False, None
    return True, _norm_accounts(u.get('accounts'))


def find_user_by_phone(phone: str):
    """按手机号查找用户。返回 (username, accounts)；未绑定返回 (None, None)。"""
    if not phone:
        return None, None
    for username, u in _load_users().items():
        if (u.get('phone') or '') == phone:
            return username, _norm_accounts(u.get('accounts'))
    return None, None


def _jwt_secret() -> str:
    secret = os.environ.get('QTMONITOR_JWT_SECRET')
    if secret:
        return secret
    path = os.path.join(app_dir(), '.jwt_secret')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            secret = f.read().strip()
        if secret:
            return secret
    except OSError:
        pass
    secret = secrets.token_hex(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(secret)
    return secret


def issue_token(username: str, accounts) -> str:
    """签发 JWT。accounts 为 None 表示全部账户。"""
    claims = {
        'sub': username,
        'accounts': 'all' if accounts is None else sorted(accounts),
        'exp': int(time.time()) + TOKEN_TTL,
    }
    return jwt.encode(claims, _jwt_secret(), algorithm=_ALG)


def verify_token(token: str):
    """验证 JWT。返回 (username, accounts)；失败返回 (None, None)。"""
    try:
        claims = jwt.decode(token or '', _jwt_secret(), algorithms=[_ALG])
    except Exception:
        return None, None
    username = claims.get('sub')
    if not username:
        return None, None
    return username, _norm_accounts(claims.get('accounts'))


def _payload_accounts(payload: dict) -> set:
    """提取指令涉及的账户集合（兼容 account_id / acc_id / account_ids）。"""
    accs = set()
    for key in ('account_id', 'acc_id'):
        v = payload.get(key)
        if v not in (None, ''):
            try:
                accs.add(int(v))
            except (TypeError, ValueError):
                pass
    v = payload.get('account_ids')
    if isinstance(v, (list, tuple, set)):
        for a in v:
            try:
                accs.add(int(a))
            except (TypeError, ValueError):
                pass
    return accs


def accounts_allowed(payload: dict, accounts) -> bool:
    """校验指令账户是否在授权集内。accounts 为 None（admin）时全部放行。

    不带任何账户字段的指令（如全局开关）仅 admin 可发。
    """
    if accounts is None:
        return True
    accs = _payload_accounts(payload)
    if not accs:
        return False
    return accs.issubset(accounts)

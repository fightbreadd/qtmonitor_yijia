#!/usr/bin/env python3
"""server_users.json 用户管理 CLI（WS 登录账号）。

用法:
  python manage_users.py add <用户名> --accounts 3,22 [--phone 13800138000]
  python manage_users.py add <用户名> --accounts all    # 管理员（全部账户）
  python manage_users.py phone <用户名> <手机号>        # 绑定/换绑手机号
  python manage_users.py list
  python manage_users.py del <用户名>

密码通过交互输入（getpass，不回显），以 bcrypt 哈希存储。
绑定手机号后，该用户可用「手机号 + 短信验证码」登录。
"""
import argparse
import getpass
import json
import os
import re
import sys

import bcrypt

from utils.resource_path import app_dir


def _path() -> str:
    return os.path.join(app_dir(), 'server_users.json')


def _load() -> dict:
    try:
        with open(_path(), 'r', encoding='utf-8') as f:
            return json.load(f)
    except OSError:
        return {'users': {}}


def _save(data: dict) -> None:
    fd = os.open(_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _parse_accounts(text: str):
    if text.strip().lower() == 'all':
        return 'all'
    try:
        return sorted({int(x) for x in text.split(',') if x.strip()})
    except ValueError:
        print('[错误] --accounts 应为 all 或逗号分隔的账户号，如 3,22')
        sys.exit(1)


_PHONE_RE = re.compile(r'^1[3-9]\d{9}$')


def _check_phone(phone: str, data: dict, exclude_user: str = None) -> str:
    """校验手机号格式与全库唯一性，不合法时直接退出。"""
    if not _PHONE_RE.match(phone or ''):
        print('[错误] 手机号格式不正确')
        sys.exit(1)
    for name, u in data.get('users', {}).items():
        if name != exclude_user and (u.get('phone') or '') == phone:
            print(f'[错误] 手机号 {phone} 已绑定给用户 {name}')
            sys.exit(1)
    return phone


def cmd_add(args):
    accounts = _parse_accounts(args.accounts)
    pw1 = getpass.getpass('密码: ')
    pw2 = getpass.getpass('确认密码: ')
    if not pw1:
        print('[错误] 密码不能为空')
        sys.exit(1)
    if pw1 != pw2:
        print('[错误] 两次输入的密码不一致')
        sys.exit(1)
    data = _load()
    user = {
        'password_hash': bcrypt.hashpw(pw1.encode('utf-8'),
                                       bcrypt.gensalt()).decode('utf-8'),
        'accounts': accounts,
    }
    if args.phone:
        user['phone'] = _check_phone(args.phone.strip(), data,
                                     exclude_user=args.username)
    data.setdefault('users', {})[args.username] = user
    _save(data)
    print(f"[OK] 用户 {args.username} 已保存，授权账户: {accounts}"
          + (f"，手机号: {user['phone']}" if args.phone else ""))


def cmd_list(_args):
    users = _load().get('users', {})
    if not users:
        print('（无用户）')
        return
    for name, u in users.items():
        phone = u.get('phone') or '-'
        print(f'{name}\taccounts={u.get("accounts")}\tphone={phone}')


def cmd_phone(args):
    data = _load()
    user = data.get('users', {}).get(args.username)
    if user is None:
        print(f'[错误] 用户 {args.username} 不存在')
        sys.exit(1)
    user['phone'] = _check_phone(args.phone.strip(), data,
                                 exclude_user=args.username)
    _save(data)
    print(f'[OK] 用户 {args.username} 已绑定手机号 {user["phone"]}')


def cmd_del(args):
    data = _load()
    if data.get('users', {}).pop(args.username, None) is None:
        print(f'[错误] 用户 {args.username} 不存在')
        sys.exit(1)
    _save(data)
    print(f'[OK] 用户 {args.username} 已删除')


def main():
    parser = argparse.ArgumentParser(description='qtmonitor WS 用户管理')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_add = sub.add_parser('add', help='新增/覆盖用户')
    p_add.add_argument('username')
    p_add.add_argument('--accounts', required=True,
                       help='all 或逗号分隔账户号，如 3,22')
    p_add.add_argument('--phone', help='绑定手机号（用于短信验证码登录）')
    p_add.set_defaults(fn=cmd_add)

    p_phone = sub.add_parser('phone', help='绑定/换绑用户手机号')
    p_phone.add_argument('username')
    p_phone.add_argument('phone')
    p_phone.set_defaults(fn=cmd_phone)

    p_list = sub.add_parser('list', help='列出用户')
    p_list.set_defaults(fn=cmd_list)

    p_del = sub.add_parser('del', help='删除用户')
    p_del.add_argument('username')
    p_del.set_defaults(fn=cmd_del)

    args = parser.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()

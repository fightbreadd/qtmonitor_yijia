#!/usr/bin/env python3
"""
qtmonitor 服务端入口
运行方式: python server.py
或后台运行: nohup python server.py > server.log 2>&1 &

认证协议（详见 server/auth.py 与 QTMONITOR_ARCHITECTURE.md）：
  连接建立后不推任何数据，客户端须在 10 秒内发送
    {"type":"login","username":..., "password":...}   或
    {"type":"auth","token":...}                      或
    {"type":"send_code","phone":...}（请求短信验证码，随后 120 秒内
     发送 {"type":"login_code","phone":..., "code":...} 完成登录）
  认证成功后回 auth_ok（含 JWT），并推送按账户过滤后的 init；
  cmd 指令的 account_id 必须属于该连接授权账户集，否则拒绝。

注意：本服务端只保护 WS 通道。客户端 UI 直连 Redis 指令队列
（ctrl:trade:switch）的通道不在本次防护范围内。
"""
import asyncio
import json
import ssl
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import websockets

from server.data_hub import DataHub
from server import auth as ws_auth
from server import sms as ws_sms
from utils.resource_path import app_dir, resource_path

hub = DataHub()

_AUTH_TIMEOUT = 10   # 秒内未收到首条认证消息则断开
_CODE_TIMEOUT = 120  # 请求验证码后等待验证码登录的总时限
# 短信验证码登录开关：默认关闭（仅密码登录），阿里云短信申请好后设为 true
_SMS_LOGIN_ENABLED = os.environ.get(
    "QTMONITOR_SMS_LOGIN", "false").lower() in ("1", "true", "yes")


def _make_ssl_context() -> ssl.SSLContext | None:
    """根据环境变量决定是否启用 WSS（自签名证书）。"""
    use_ssl = os.environ.get("QTMONITOR_WS_SSL", "true").lower() in ("1", "true", "yes")
    if not use_ssl:
        return None
    cert_path = resource_path("ssl/ws/server.crt")
    # 服务端私钥不打包进 exe，放在应用目录的 ssl_server/ 下
    key_path = os.path.join(app_dir(), "ssl_server", "server.key")
    if not os.path.isfile(cert_path) or not os.path.isfile(key_path):
        print(f"[warn] 未找到 WSS 证书 ({cert_path}) 或私钥 ({key_path})，回退到明文 ws://")
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile=cert_path, keyfile=key_path)
    return context


async def _reply_auth_ok(websocket, username, acc_filter, token):
    await websocket.send(json.dumps({
        "type": "auth_ok",
        "token": token,
        "accounts": "all" if acc_filter is None else sorted(acc_filter),
    }))


async def _authenticate(websocket):
    """等待并处理 login/auth/send_code/login_code 消息。

    成功返回 (username, acc_filter)，失败返回 None。
    首条消息须在 _AUTH_TIMEOUT 秒内到达；收到 send_code 后总时限放宽到
    _CODE_TIMEOUT 秒，供用户等待短信并输入验证码。
    """
    deadline = asyncio.get_event_loop().time() + _AUTH_TIMEOUT
    while True:
        try:
            raw = await asyncio.wait_for(
                websocket.recv(), timeout=max(0.1, deadline - asyncio.get_event_loop().time()))
            msg = json.loads(raw)
        except Exception:
            return None
        mtype = msg.get("type")
        if mtype in ("send_code", "login_code") and not _SMS_LOGIN_ENABLED:
            if mtype == "send_code":
                await websocket.send(json.dumps(
                    {"type": "code_sent", "ok": False,
                     "reason": "验证码登录未启用"}))
                continue
            await websocket.send(json.dumps(
                {"type": "auth_fail", "reason": "验证码登录未启用"}))
            return None
        if mtype == "send_code":
            phone = msg.get("phone") or ""
            username, _ = ws_auth.find_user_by_phone(phone)
            if not username:
                await websocket.send(json.dumps(
                    {"type": "code_sent", "ok": False,
                     "reason": "手机号未绑定账号"}))
                continue
            ok, err = ws_sms.request_code(phone)
            if ok:
                print(f"[auth] 验证码已发送 phone={phone}")
                await websocket.send(json.dumps(
                    {"type": "code_sent", "ok": True}))
                deadline = asyncio.get_event_loop().time() + _CODE_TIMEOUT
            else:
                await websocket.send(json.dumps(
                    {"type": "code_sent", "ok": False, "reason": err}))
            continue
        if mtype == "login_code":
            phone = msg.get("phone") or ""
            username, acc_filter = ws_auth.find_user_by_phone(phone)
            if not username:
                await websocket.send(json.dumps(
                    {"type": "auth_fail", "reason": "手机号未绑定账号"}))
                return None
            if not ws_sms.verify_code(phone, msg.get("code") or ""):
                print(f"[auth] 验证码登录失败 phone={phone}")
                await websocket.send(json.dumps(
                    {"type": "auth_fail", "reason": "验证码错误或已过期"}))
                return None
            token = ws_auth.issue_token(username, acc_filter)
            await _reply_auth_ok(websocket, username, acc_filter, token)
            return username, acc_filter
        if mtype == "login":
            username = msg.get("username") or ""
            ok, acc_filter = ws_auth.verify_password(username, msg.get("password") or "")
            if not ok:
                print(f"[auth] 登录失败 user={username}")
                await websocket.send(json.dumps(
                    {"type": "auth_fail", "reason": "用户名或密码错误"}))
                return None
            token = ws_auth.issue_token(username, acc_filter)
            await _reply_auth_ok(websocket, username, acc_filter, token)
            return username, acc_filter
        if mtype == "auth":
            username, acc_filter = ws_auth.verify_token(msg.get("token") or "")
            if not username:
                await websocket.send(json.dumps(
                    {"type": "auth_fail", "reason": "token 无效或已过期"}))
                return None
            await _reply_auth_ok(websocket, username, acc_filter, msg.get("token"))
            return username, acc_filter
        await websocket.send(json.dumps(
            {"type": "auth_fail", "reason": "需要先登录"}))
        return None


async def handler(websocket):
    auth = await _authenticate(websocket)
    if auth is None:
        await websocket.close()
        return
    username, acc_filter = auth
    hub.add_client(websocket, acc_filter)
    print(f"[auth] {username} 已认证 "
          f"(accounts={'all' if acc_filter is None else sorted(acc_filter)})")
    await hub.send_init(websocket)
    try:
        async for message in websocket:
            try:
                msg = json.loads(message)
                # 指令转发：校验 account_id 归属后由 data.ctrl 写入 Redis
                if msg.get("type") == "cmd":
                    payload = msg.get("payload", {})
                    if not ws_auth.accounts_allowed(payload, acc_filter):
                        print(f"[auth] 越权指令已拒绝 user={username} payload={payload}")
                        await websocket.send(json.dumps(
                            {"type": "error", "reason": "account not allowed"}))
                        continue
                    from data.ctrl import send as _send_ctrl
                    _send_ctrl(payload)
            except Exception as e:
                print(f"[handler] msg error: {e}")
    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        hub.remove_client(websocket)


async def main():
    hub.set_loop(asyncio.get_event_loop())
    hub.start_workers()
    host = os.environ.get("QTMONITOR_HOST", "0.0.0.0")
    port = int(os.environ.get("QTMONITOR_PORT", "8765"))
    ssl_context = _make_ssl_context()
    scheme = "wss" if ssl_context else "ws"
    async with websockets.serve(handler, host, port, ssl=ssl_context):
        print(f"[server] WebSocket started on {scheme}://{host}:{port}")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())

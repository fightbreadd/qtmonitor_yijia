#!/usr/bin/env python3
"""
qtmonitor 服务端入口
运行方式: python server.py
或后台运行: nohup python server.py > server.log 2>&1 &
"""
import asyncio
import json
import ssl
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import websockets

from server.data_hub import DataHub
from utils.resource_path import app_dir, resource_path

hub = DataHub()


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


async def handler(websocket):
    hub.add_client(websocket)
    await hub.send_init(websocket)
    try:
        async for message in websocket:
            try:
                msg = json.loads(message)
                # 目前只接收指令转发，由 data.ctrl 处理
                if msg.get("type") == "cmd":
                    from data.ctrl import send as _send_ctrl
                    _send_ctrl(msg.get("payload", {}))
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

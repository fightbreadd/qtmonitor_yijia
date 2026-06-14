#!/usr/bin/env python3
"""
qtmonitor 服务端入口
运行方式: python server.py
或后台运行: nohup python server.py > server.log 2>&1 &
"""
import asyncio
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import websockets

from server.data_hub import DataHub

hub = DataHub()


async def handler(websocket, path):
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
    async with websockets.serve(handler, host, port):
        print(f"[server] WebSocket started on ws://{host}:{port}")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())

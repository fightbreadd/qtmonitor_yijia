import json
import threading
import time

import websocket


class WSClient:
    """
    qtmonitor 瘦客户端 WebSocket 封装。
    连接服务端接收实时数据推送，支持断线自动重连。
    """

    def __init__(self, url="ws://111.9.14.34:8765"):
        self.url = url
        self.ws = None
        self.thread = None
        self.callbacks = {}
        self.connected = False
        self._init_data = None
        self._init_event = threading.Event()
        self._should_reconnect = True

    def on(self, msg_type, callback):
        """注册消息回调: on('tick', lambda data: ...)"""
        self.callbacks.setdefault(msg_type, []).append(callback)

    def _emit(self, msg_type, data):
        for cb in self.callbacks.get(msg_type, []):
            try:
                cb(data)
            except Exception as e:
                print(f"[ws callback] error: {e}")

    def connect(self):
        def on_message(ws, message):
            try:
                msg = json.loads(message)
                msg_type = msg.get("type")
                # init 消息结构特殊，整包都是 data
                if msg_type == "init":
                    self._init_data = msg
                    self._init_event.set()
                    self._emit("init", msg)
                elif "data" in msg:
                    self._emit(msg_type, msg["data"])
                else:
                    self._emit(msg_type, msg)
            except Exception as e:
                print(f"[ws client] parse error: {e}")

        def on_open(ws):
            self.connected = True
            print("[ws client] connected")

        def on_close(ws, close_status_code, close_msg):
            self.connected = False
            print(f"[ws client] closed: {close_status_code} {close_msg}")
            if self._should_reconnect:
                time.sleep(3)
                self.connect()

        def on_error(ws, error):
            print(f"[ws client] error: {error}")

        self.ws = websocket.WebSocketApp(
            self.url,
            on_open=on_open,
            on_message=on_message,
            on_error=on_error,
            on_close=on_close,
        )
        self.thread = threading.Thread(target=self.ws.run_forever)
        self.thread.daemon = True
        self.thread.start()

    def wait_for_init(self, timeout=30):
        """阻塞等待服务端发送 init 数据，返回后用于启动 MainWindow。"""
        self._init_event.wait(timeout=timeout)
        return self._init_data

    def send_cmd(self, payload):
        """发送指令到服务端（服务端会调用 data.ctrl.send 写入 Redis）。"""
        if self.ws and self.connected:
            self.ws.send(json.dumps({"type": "cmd", "payload": payload}))

    def close(self):
        self._should_reconnect = False
        if self.ws:
            self.ws.close()

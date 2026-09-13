import json
import os
import ssl
import threading
import time

import websocket

from utils.resource_path import resource_path


def _make_ssl_options(url: str):
    """为 wss:// 构造 sslopt。自签名证书默认跳过服务端主机名校验。"""
    if not url.startswith("wss://"):
        return None
    cert_path = resource_path("ssl/ws/server.crt")
    if os.path.isfile(cert_path):
        return {
            "ca_certs": cert_path,
            "cert_reqs": ssl.CERT_REQUIRED,
            "check_hostname": False,
        }
    # 未找到证书时降级为加密但不校验（仅用于开发/测试）
    print(f"[ws client] warn: wss cert not found at {cert_path}, skip verification")
    return {"cert_reqs": ssl.CERT_NONE}


class WSClient:
    """
    qtmonitor 瘦客户端 WebSocket 封装。
    连接服务端接收实时数据推送，支持断线自动重连。
    """

    def __init__(self, url="wss://127.0.0.1:8765"):
        self.url = url
        self.ws = None
        self.thread = None
        self.callbacks = {}
        self.connected = False
        self._init_data = None
        self._init_event = threading.Event()
        self._should_reconnect = True
        # 认证状态（JWT，见 server/auth.py）
        self.token = None
        self.auth_ok = False
        self.auth_error = None
        self._auth_event = threading.Event()
        # 短信验证码发送结果（登录前 send_code 流程）
        self.code_sent_ok = False
        self.code_sent_error = None
        self._code_event = threading.Event()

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
                elif msg_type == "auth_ok":
                    self.token = msg.get("token")
                    self.auth_ok = True
                    self.auth_error = None
                    self._auth_event.set()
                    self._emit("auth_ok", msg)
                elif msg_type == "auth_fail":
                    self.auth_ok = False
                    self.auth_error = msg.get("reason", "认证失败")
                    self._should_reconnect = False  # 认证失败不再自动重连
                    self._auth_event.set()
                    self._emit("auth_fail", msg)
                elif msg_type == "code_sent":
                    self.code_sent_ok = bool(msg.get("ok"))
                    self.code_sent_error = msg.get("reason")
                    self._code_event.set()
                    self._emit("code_sent", msg)
                elif "data" in msg:
                    self._emit(msg_type, msg["data"])
                else:
                    self._emit(msg_type, msg)
            except Exception as e:
                print(f"[ws client] parse error: {e}")

        def on_open(ws):
            self.connected = True
            print("[ws client] connected")
            # 已有 token 时自动重认证（断线重连场景）
            if self.token:
                self._auth_event.clear()
                self.auth_ok = False
                try:
                    ws.send(json.dumps({"type": "auth", "token": self.token}))
                except Exception as e:
                    print(f"[ws client] re-auth send error: {e}")

        def on_close(ws, close_status_code, close_msg):
            self.connected = False
            print(f"[ws client] closed: {close_status_code} {close_msg}")
            if self._should_reconnect:
                time.sleep(3)
                self.connect()

        def on_error(ws, error):
            print(f"[ws client] error: {error}")

        sslopt = _make_ssl_options(self.url)
        self.ws = websocket.WebSocketApp(
            self.url,
            on_open=on_open,
            on_message=on_message,
            on_error=on_error,
            on_close=on_close,
        )
        # sslopt 是 run_forever 的参数，不是 WebSocketApp 构造参数
        kwargs = {"sslopt": sslopt} if sslopt else {}
        self.thread = threading.Thread(target=self.ws.run_forever, kwargs=kwargs)
        self.thread.daemon = True
        self.thread.start()

    def wait_for_init(self, timeout=30):
        """阻塞等待服务端发送 init 数据，返回后用于启动 MainWindow。"""
        self._init_event.wait(timeout=timeout)
        return self._init_data

    def login(self, username, password):
        """发送登录请求；结果通过 wait_for_auth() 获取。"""
        self._auth_event.clear()
        self.auth_ok = False
        self.auth_error = None
        self._should_reconnect = True
        if self.ws and self.connected:
            self.ws.send(json.dumps({
                "type": "login", "username": username, "password": password}))

    def wait_for_auth(self, timeout=12):
        """阻塞等待认证结果，返回 (ok, error)。"""
        self._auth_event.wait(timeout=timeout)
        return self.auth_ok, self.auth_error

    def send_sms_code(self, phone):
        """请求服务端发送短信验证码；结果通过 wait_for_code_sent() 获取。"""
        self._code_event.clear()
        self.code_sent_ok = False
        self.code_sent_error = None
        if self.ws and self.connected:
            self.ws.send(json.dumps({"type": "send_code", "phone": phone}))

    def wait_for_code_sent(self, timeout=8):
        """阻塞等待验证码发送结果，返回 (ok, error)。"""
        if not self._code_event.wait(timeout=timeout):
            return False, "等待验证码发送结果超时"
        return self.code_sent_ok, self.code_sent_error

    def login_by_code(self, phone, code):
        """短信验证码登录；结果通过 wait_for_auth() 获取。"""
        self._auth_event.clear()
        self.auth_ok = False
        self.auth_error = None
        self._should_reconnect = True
        if self.ws and self.connected:
            self.ws.send(json.dumps({
                "type": "login_code", "phone": phone, "code": code}))

    def send_cmd(self, payload):
        """发送指令到服务端（服务端会调用 data.ctrl.send 写入 Redis）。"""
        if self.ws and self.connected:
            self.ws.send(json.dumps({"type": "cmd", "payload": payload}))

    def close(self):
        self._should_reconnect = False
        if self.ws:
            self.ws.close()

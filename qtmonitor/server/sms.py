"""短信验证码发送抽象层 + 验证码管理。

服务商通过环境变量 QTMONITOR_SMS_PROVIDER 选择：
  aliyun  —— 阿里云短信（需 pip install alibabacloud_dysmsapi20170525）
  tencent —— 腾讯云短信（需 pip install tencentcloud-sdk-python-sms）
  log     —— 打印到服务端日志（默认，开发/联调用）

阿里云凭证环境变量：
  QTMONITOR_ALIYUN_AK_ID / QTMONITOR_ALIYUN_AK_SECRET /
  QTMONITOR_ALIYUN_SMS_SIGN / QTMONITOR_ALIYUN_SMS_TEMPLATE
腾讯云凭证环境变量：
  QTMONITOR_TC_SECRET_ID / QTMONITOR_TC_SECRET_KEY /
  QTMONITOR_TC_SMS_SDK_APPID / QTMONITOR_TC_SMS_SIGN / QTMONITOR_TC_SMS_TEMPLATE
模板中约定使用单个变量（验证码），如阿里云 {"code":"123456"}、腾讯云模板参数列表 ["123456"]。

验证码策略：6 位数字，有效期 5 分钟，60 秒重发冷却，最多 5 次校验尝试。
存储在服务端内存（单进程），服务重启后已发出的验证码失效。
"""

import os
import re
import secrets
import threading
import time

CODE_TTL = 5 * 60        # 验证码有效期：5 分钟
RESEND_COOLDOWN = 60     # 重发冷却：60 秒
MAX_ATTEMPTS = 5         # 单验证码最多校验尝试次数

_PHONE_RE = re.compile(r'^1[3-9]\d{9}$')

# phone -> {"code": str, "expires": float, "last_send": float, "attempts": int}
_codes = {}
_lock = threading.Lock()


def valid_phone(phone: str) -> bool:
    return bool(_PHONE_RE.match(phone or ''))


# ── 短信发送抽象层 ─────────────────────────────────────────

class BaseSMSSender:
    def send_code(self, phone: str, code: str):
        """发送验证码。返回 (ok, err)。"""
        raise NotImplementedError


class LogSMSSender(BaseSMSSender):
    """开发用：验证码打印到服务端日志。"""

    def send_code(self, phone, code):
        print(f'[sms] 验证码 phone={phone} code={code}（log 模式，未真实发送）')
        return True, None


class AliyunSMSSender(BaseSMSSender):
    """阿里云短信（可选依赖 alibabacloud_dysmsapi20170525）。"""

    def __init__(self):
        from alibabacloud_dysmsapi20170525.client import Client
        from alibabacloud_tea_openapi import models as open_api_models

        ak_id = os.environ.get('QTMONITOR_ALIYUN_AK_ID', '')
        ak_secret = os.environ.get('QTMONITOR_ALIYUN_AK_SECRET', '')
        self.sign = os.environ.get('QTMONITOR_ALIYUN_SMS_SIGN', '')
        self.template = os.environ.get('QTMONITOR_ALIYUN_SMS_TEMPLATE', '')
        if not all([ak_id, ak_secret, self.sign, self.template]):
            raise RuntimeError('阿里云短信凭证未配置完整（QTMONITOR_ALIYUN_*）')
        config = open_api_models.Config(access_key_id=ak_id,
                                        access_key_secret=ak_secret)
        config.endpoint = 'dysmsapi.aliyuncs.com'
        self._client = Client(config)

    def send_code(self, phone, code):
        from alibabacloud_dysmsapi20170525 import models as sms_models

        req = sms_models.SendSmsRequest(
            phone_numbers=phone,
            sign_name=self.sign,
            template_code=self.template,
            template_param=f'{{"code":"{code}"}}',
        )
        try:
            resp = self._client.send_sms(req)
            body = resp.body
            if body.code == 'OK':
                return True, None
            err = f'{body.code}: {body.message}'
            print(f'[sms] 阿里云发送失败 phone={phone} {err}')
            return False, '短信发送失败，请稍后再试'
        except Exception as e:
            print(f'[sms] 阿里云发送异常 phone={phone}: {e}')
            return False, '短信服务不可用'


class TencentSMSSender(BaseSMSSender):
    """腾讯云短信（可选依赖 tencentcloud-sdk-python-sms）。"""

    def __init__(self):
        from tencentcloud.common import credential
        from tencentcloud.sms.v20210111 import sms_client

        secret_id = os.environ.get('QTMONITOR_TC_SECRET_ID', '')
        secret_key = os.environ.get('QTMONITOR_TC_SECRET_KEY', '')
        self.app_id = os.environ.get('QTMONITOR_TC_SMS_SDK_APPID', '')
        self.sign = os.environ.get('QTMONITOR_TC_SMS_SIGN', '')
        self.template = os.environ.get('QTMONITOR_TC_SMS_TEMPLATE', '')
        if not all([secret_id, secret_key, self.app_id, self.sign, self.template]):
            raise RuntimeError('腾讯云短信凭证未配置完整（QTMONITOR_TC_*）')
        cred = credential.Credential(secret_id, secret_key)
        self._client = sms_client.SmsClient(cred, 'ap-guangzhou')

    def send_code(self, phone, code):
        from tencentcloud.sms.v20210111 import models as sms_models

        req = sms_models.SendSmsRequest()
        req.SmsSdkAppId = self.app_id
        req.SignName = self.sign
        req.TemplateId = self.template
        req.TemplateParamSet = [code]
        req.PhoneNumberSet = [f'+86{phone}']
        try:
            resp = self._client.SendSms(req)
            status = resp.SendStatusSet[0]
            if status.Code == 'Ok':
                return True, None
            print(f'[sms] 腾讯云发送失败 phone={phone} '
                  f'{status.Code}: {status.Message}')
            return False, '短信发送失败，请稍后再试'
        except Exception as e:
            print(f'[sms] 腾讯云发送异常 phone={phone}: {e}')
            return False, '短信服务不可用'


_sender = None
_sender_lock = threading.Lock()


def get_sender() -> BaseSMSSender:
    """按 QTMONITOR_SMS_PROVIDER 选择服务商（默认 log）。"""
    global _sender
    with _sender_lock:
        if _sender is not None:
            return _sender
        provider = os.environ.get('QTMONITOR_SMS_PROVIDER', 'log').lower()
        if provider == 'aliyun':
            try:
                _sender = AliyunSMSSender()
            except Exception as e:
                print(f'[sms] 阿里云短信初始化失败，回退 log 模式: {e}')
                _sender = LogSMSSender()
        elif provider == 'tencent':
            try:
                _sender = TencentSMSSender()
            except Exception as e:
                print(f'[sms] 腾讯云短信初始化失败，回退 log 模式: {e}')
                _sender = LogSMSSender()
        else:
            _sender = LogSMSSender()
        return _sender


# ── 验证码管理 ────────────────────────────────────────────

def request_code(phone: str):
    """生成并发送验证码。返回 (ok, err)。"""
    if not valid_phone(phone):
        return False, '手机号格式不正确'
    with _lock:
        rec = _codes.get(phone)
        now = time.time()
        if rec and now - rec['last_send'] < RESEND_COOLDOWN:
            wait = int(RESEND_COOLDOWN - (now - rec['last_send']))
            return False, f'发送过于频繁，请 {wait} 秒后再试'
        code = f'{secrets.randbelow(1000000):06d}'
        _codes[phone] = {
            'code': code,
            'expires': now + CODE_TTL,
            'last_send': now,
            'attempts': 0,
        }
    ok, err = get_sender().send_code(phone, code)
    if not ok:
        with _lock:
            _codes.pop(phone, None)
        return False, err or '短信服务不可用'
    return True, None


def verify_code(phone: str, code: str) -> bool:
    """校验验证码（一次性，超过尝试次数或过期作废）。"""
    with _lock:
        rec = _codes.get(phone)
        if not rec:
            return False
        if time.time() > rec['expires']:
            _codes.pop(phone, None)
            return False
        rec['attempts'] += 1
        if rec['attempts'] > MAX_ATTEMPTS:
            _codes.pop(phone, None)
            return False
        if secrets.compare_digest(rec['code'], code or ''):
            _codes.pop(phone, None)
            return True
        return False


def _reset_for_test():
    """测试辅助：清空验证码存储与 sender 缓存。"""
    global _sender
    with _lock:
        _codes.clear()
    with _sender_lock:
        _sender = None

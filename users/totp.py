import base64
import hmac
import secrets
import time
from urllib.parse import quote, urlencode

import segno


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii')


def enrollment_qr(username, secret):
    issuer = 'Pycrocosm'
    label = f'{quote(issuer, safe="")}:{quote(username, safe="")}'
    parameters = urlencode({
        'secret': secret, 'issuer': issuer, 'algorithm': 'SHA1', 'digits': 6, 'period': 30,
    })
    return segno.make_qr(f'otpauth://totp/{label}?{parameters}').png_data_uri(scale=5)


def code_for_step(secret, step):
    digest = hmac.digest(base64.b32decode(secret), step.to_bytes(8, 'big'), 'sha1')
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], 'big') & 0x7fffffff
    return f'{value % 1_000_000:06d}'


def matching_step(secret, code, now, last_step=-1):
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None

    step = now // 30
    for candidate in (step, step - 1, step + 1):
        if candidate >= 0 and candidate > last_step and hmac.compare_digest(
            code_for_step(secret, candidate), code
        ):
            return candidate
    return None


def verify(device, code):
    now = int(time.time())
    if device.retry_at > now:
        return False

    step = matching_step(device.secret, code, now, device.last_step)
    if step is None:
        device.failures += 1
        if device.failures >= 5:
            device.failures = 0
            device.retry_at = now + 60
        device.save(update_fields=['failures', 'retry_at'])
        return False

    device.last_step = step
    device.failures = 0
    device.retry_at = 0
    device.save(update_fields=['last_step', 'failures', 'retry_at'])
    return True

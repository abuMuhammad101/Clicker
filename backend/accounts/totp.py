"""Time-based one-time codes (RFC 6238: SHA-1, 30 seconds, 6 digits), as authenticator apps expect."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

PERIOD = 30


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret, step):
    digest = hmac.new(base64.b32decode(secret), struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f'{number % 1_000_000:06d}'


def matching_step(secret, code, after=0, now=None):
    """The step `code` belongs to, allowing a clock one step out; None if wrong or already used."""
    step = int((time.time() if now is None else now) // PERIOD)
    for candidate in (step, step - 1, step + 1):
        if candidate > after and hmac.compare_digest(code_at(secret, candidate), code):
            return candidate
    return None


def uri(secret, account, issuer='Clicker'):
    query = urlencode({'secret': secret, 'issuer': issuer})
    return f'otpauth://totp/{quote(issuer)}:{quote(account)}?{query}'

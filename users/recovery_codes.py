import hashlib
import secrets
import time

from .models import SecondFactor
from .security_email import notify_account


def new_codes():
    codes = [secrets.token_hex(16).upper() for _ in range(10)]
    return ['-'.join(code[i:i + 8] for i in range(0, len(code), 8)) for code in codes]


def code_hash(code):
    normalized = code.replace('-', '').replace(' ', '').upper()
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def enroll(user, **factor_fields):
    codes = new_codes()
    _, created = SecondFactor.objects.get_or_create(user=user, defaults={
        **factor_fields, 'recovery_code_hashes': [code_hash(code) for code in codes],
    })
    return codes if created else None


def replace_codes(factor):
    codes = new_codes()
    factor.recovery_code_hashes = [code_hash(code) for code in codes]
    factor.save(update_fields=['recovery_code_hashes'])
    return codes


def consume(request, factor, code):
    digest = code_hash(code)
    if digest not in factor.recovery_code_hashes:
        return False

    factor.recovery_code_hashes.remove(digest)
    factor.save(update_fields=['recovery_code_hashes'])
    request.session['second_factor_recovery'] = {'factor': factor.pk, 'expires': int(time.time()) + 600}
    notify_account(
        factor.user,
        'A recovery code was used',
        'A two-factor recovery code was used to sign in to your Pycrocosm account. '
        'If this was unexpected, contact your site administrator.',
    )
    return True


def can_remove(request, factor):
    recovery = request.session.get('second_factor_recovery')
    return bool(recovery and factor and recovery['factor'] == factor.pk and recovery['expires'] > time.time())

from datetime import timedelta
from functools import wraps
from ipaddress import ip_address
from math import ceil
from random import randrange

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone

from pycrocosm.ratelimit import get_client_ip

from .models import PasswordAttempt


class PasswordAttemptsExceeded(Exception):
    def __init__(self, wait):
        self.wait = wait
        super().__init__(wait)


def reserve(request):
    """Count a password check before running its password hash."""
    limit = settings.LOGIN_RATE_LIMIT_REQUESTS
    window = settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    if limit <= 0 or window <= 0:
        return None

    try:
        address = str(ip_address(get_client_ip(request)))
    except ValueError:
        address = ''

    now = timezone.now()
    # Remove abandoned entries occasionally, using the expiry index.
    if randrange(100) == 0:
        PasswordAttempt.objects.filter(expires_at__lte=now).delete()

    with transaction.atomic():
        counter, created = PasswordAttempt.objects.select_for_update().get_or_create(
            address=address, defaults={'expires_at': now + timedelta(seconds=window), 'count': 1},
        )
        if not created:
            now = timezone.now()
            if counter.expires_at <= now:
                counter.expires_at = now + timedelta(seconds=window)
                counter.count = 0

            if counter.count >= limit:
                raise PasswordAttemptsExceeded(ceil((counter.expires_at - now).total_seconds()))

            counter.count += 1
            counter.save(update_fields=['count', 'expires_at'])
    return counter


def release(counter):
    """Refund a successful Basic password check within its original window."""
    if counter is not None:
        PasswordAttempt.objects.filter(
            address=counter.address, expires_at=counter.expires_at, count__gt=0,
        ).update(count=F('count') - 1)


def limit_password_posts(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.method == 'POST':
            try:
                reserve(request)
            except PasswordAttemptsExceeded as error:
                return HttpResponse(
                    'Too many requests', status=429, content_type='text/plain',
                    headers={'Retry-After': str(error.wait)},
                )
        return view(request, *args, **kwargs)

    return wrapped

import time

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from pycrocosm.ratelimit import rate_limit

from .models import TOTPDevice
from .totp import matching_step, new_secret, verify
from .totp_forms import TOTPSettingsForm


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
@rate_limit('totp-settings', 'LOGIN_RATE_LIMIT_REQUESTS', 'LOGIN_RATE_LIMIT_WINDOW_SECONDS')
def settings(request):
    enabled = TOTPDevice.objects.filter(user=request.user).exists()
    secret = None
    if not enabled:
        enrollment = request.session.get('totp_enrollment')
        now = int(time.time())
        if enrollment and enrollment['user'] == request.user.pk and enrollment['expires'] > now:
            secret = enrollment['secret']
        else:
            secret = new_secret()
            request.session['totp_enrollment'] = {
                'user': request.user.pk, 'secret': secret, 'expires': now + 600,
            }

    form = TOTPSettingsForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        code = form.cleaned_data['totp_code']
        action = request.POST.get('action')
        if not request.user.check_password(form.cleaned_data['password']):
            form.add_error('password', 'Enter your current password.')
        elif enabled and action == 'disable':
            if verify(request.user, code, disable=True):
                request.session.pop('totp_enrollment', None)
                return redirect('totp_settings')
            form.add_error('totp_code', 'Enter a current, unused code and try again.')
        elif not enabled and action == 'enable':
            step = matching_step(secret, code, int(time.time()))
            if step is not None:
                TOTPDevice.objects.get_or_create(
                    user=request.user, defaults={'secret': secret, 'last_step': step},
                )
                request.session.pop('totp_enrollment', None)
                return redirect('totp_settings')
            form.add_error('totp_code', 'Enter a current code for the setup key shown below.')
        else:
            return redirect('totp_settings')

    return render(request, 'registration/totp_settings.html', {
        'form': form, 'enabled': enabled, 'secret': secret,
    })

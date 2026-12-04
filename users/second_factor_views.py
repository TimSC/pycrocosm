import time

from django.conf import settings as django_settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect, render
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from webauthn.helpers import options_to_json_dict

from .login import pending_login
from .models import SecondFactor
from .password_attempts import limit_password_posts
from .recovery_codes import can_remove, enroll
from .second_factor import regenerate_recovery_codes, verify
from .second_factor_forms import PasswordlessOptionsForm, SecondFactorSettingsForm
from .totp import enrollment_qr, matching_step, new_secret
from .webauthn import authentication_options, issue_options, register, relying_party, remember_challenge


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
@limit_password_posts
def settings(request):
    device = SecondFactor.objects.filter(user=request.user).first()
    rp = relying_party(request)
    secret = None
    if device is None:
        enrollment = request.session.get('totp_enrollment')
        now = int(time.time())
        if enrollment and enrollment['user'] == request.user.pk and enrollment['expires'] > now:
            secret = enrollment['secret']
        else:
            secret = new_secret()
            request.session['totp_enrollment'] = {
                'user': request.user.pk, 'secret': secret, 'expires': now + 600,
            }

    form = SecondFactorSettingsForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        code = form.cleaned_data['totp_code']
        action = request.POST.get('action')
        if not request.user.check_password(form.cleaned_data['password']):
            form.add_error('password', 'Enter your current password.')
        elif device and action in ('disable', 'recover'):
            if verify(request, request.user, form.cleaned_data, purpose=action):
                request.session.pop('totp_enrollment', None)
                return redirect('totp_settings')
            form.add_error(None, 'Verify with your enrolled second factor and try again.')
        elif device and action == 'recovery-codes':
            codes = regenerate_recovery_codes(request, request.user, form.cleaned_data)
            if codes:
                return render(request, 'registration/recovery_codes.html', {'codes': codes})
            form.add_error(None, 'Verify with your enrolled second factor and try again.')
        elif device and action in ('enable-passwordless', 'disable-passwordless'):
            if verify(request, request.user, form.cleaned_data, purpose=action):
                return redirect('totp_settings')
            if action == 'enable-passwordless':
                form.add_error(None, 'To enable passwordless sign-in, verify locally with your enrolled key or passkey.')
            else:
                form.add_error(None, 'Could not verify your enrolled security key or passkey. Try again.')
        elif device is None and action == 'register':
            codes = register(request, request.user, form.cleaned_data['webauthn_response'])
            if codes:
                request.session.pop('totp_enrollment', None)
                return render(request, 'registration/recovery_codes.html', {'codes': codes})
            form.add_error(None, 'Could not register your security key or passkey. Start setup again.')
        elif device is None and action == 'enable':
            step = matching_step(secret, code, int(time.time()))
            if step is not None:
                codes = enroll(request.user, secret=secret, last_step=step)
                request.session.pop('totp_enrollment', None)
                if codes:
                    return render(request, 'registration/recovery_codes.html', {'codes': codes})
                return redirect('totp_settings')
            form.add_error('totp_code', 'Enter a current code for the setup key shown below.')
        else:
            return redirect('totp_settings')

    return render(request, 'registration/totp_settings.html', {
        'form': form, 'device': device, 'secret': secret, 'webauthn_available': rp is not None,
        'can_remove_lost_factor': can_remove(request, device),
        'totp_qr': enrollment_qr(request.user.get_username(), secret) if secret else None,
        'webauthn_configured': bool(django_settings.WEBAUTHN_ORIGIN),
    })


@never_cache
@require_POST
@limit_password_posts
def login_options(request):
    rp = relying_party(request)
    if rp and request.POST.get('action') == 'passwordless':
        return passwordless_options(request, rp[0])

    if rp:
        _, user, device = pending_login(request)
        if device and device.method == SecondFactor.Method.WEBAUTHN:
            options = issue_options(request, user, rp[0], 'login', device=device)
            return JsonResponse(options_to_json_dict(options))
    return HttpResponseBadRequest('Start sign-in again to use your enrolled security key or passkey.')


def passwordless_options(request, rp_id):
    form = PasswordlessOptionsForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest('Enter your username.')
    username = form.cleaned_data['username']
    device = SecondFactor.objects.select_related('user').filter(
        user__username=username, user__is_active=True,
        method=SecondFactor.Method.WEBAUTHN, passwordless=True,
    ).first()
    if device:
        options = issue_options(request, device.user, rp_id, 'passwordless', device=device)
    else:
        # Use the same response shape for accounts without passwordless sign-in.
        placeholder = salted_hmac('webauthn-passwordless', username, algorithm='sha256').digest()
        options = authentication_options(rp_id, placeholder, 'passwordless')
        remember_challenge(request, None, options.challenge, 'passwordless')
    return JsonResponse(options_to_json_dict(options))


@login_required
@never_cache
@require_POST
@limit_password_posts
def settings_options(request):
    rp = relying_party(request)
    form = SecondFactorSettingsForm(request.POST)
    if not rp or not form.is_valid() or not request.user.check_password(form.cleaned_data['password']):
        return HttpResponseBadRequest('Check your current password and try again.')

    user = request.user
    device = SecondFactor.objects.filter(user=user).first()
    action = request.POST.get('action')
    if device is None and action in ('security-key', 'passkey'):
        options = issue_options(request, user, rp[0], 'register', hardware=action == 'security-key')
    elif (
        device and device.method == SecondFactor.Method.WEBAUTHN
        and action in ('disable', 'enable-passwordless', 'disable-passwordless', 'recovery-codes')
    ):
        options = issue_options(request, user, rp[0], action, device=device)
    else:
        return HttpResponseBadRequest('Reload the settings page to check your enrolled method.')
    return JsonResponse(options_to_json_dict(options))

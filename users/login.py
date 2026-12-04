import time

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .models import SecondFactor
from .password_attempts import limit_password_posts
from .second_factor import verify
from .second_factor_forms import (
    AdminSecondFactorAuthenticationForm,
    LoginVerificationForm,
    SecondFactorAuthenticationForm,
)
from .webauthn import relying_party

PENDING_LOGIN = 'pending_second_factor_login'


class AccountLoginView(LoginView):
    authentication_form = SecondFactorAuthenticationForm
    admin_login = False
    verification_route = 'login_verification'

    def post(self, request, *args, **kwargs):
        request.session.pop(PENDING_LOGIN, None)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        user = form.get_user()
        if not form.passwordless:
            factor = SecondFactor.objects.filter(user=user).first()
            if factor:
                self.request.session.cycle_key()
                self.request.session[PENDING_LOGIN] = {
                    'user': user.pk, 'backend': user.backend, 'factor': factor.pk,
                    'auth_hash': user.get_session_auth_hash(),
                    'admin': self.admin_login, 'next': self.get_success_url(),
                    'expires': time.time() + 300,
                }
                return redirect(self.verification_route)
        return super().form_valid(form)


class AdminLoginView(AccountLoginView):
    authentication_form = AdminSecondFactorAuthenticationForm
    template_name = 'registration/admin_login.html'
    admin_login = True
    verification_route = 'admin_login_verification'
    next_page = 'admin:index'


def pending_login(request, *, admin=None):
    pending = request.session.get(PENDING_LOGIN)
    if not pending or (admin is not None and pending['admin'] != admin):
        return None, None, None

    user = get_user_model().objects.filter(pk=pending['user'], is_active=True).first()
    if (
        pending['expires'] <= time.time() or pending['backend'] not in settings.AUTHENTICATION_BACKENDS
        or user is None or (pending['admin'] and not user.is_staff)
        or not constant_time_compare(user.get_session_auth_hash(), pending['auth_hash'])
    ):
        request.session.pop(PENDING_LOGIN, None)
        return None, None, None

    factor = SecondFactor.objects.filter(pk=pending['factor'], user=user).first()
    if factor is None:
        request.session.pop(PENDING_LOGIN, None)
        return None, None, None
    return pending, user, factor


@login_not_required
@sensitive_post_parameters()
@csrf_protect
@never_cache
@require_http_methods(['GET', 'POST'])
@limit_password_posts
def verify_login(request, *, admin=False):
    pending, user, factor = pending_login(request, admin=admin)
    login_route = 'admin:login' if admin else 'accounts:login'
    if pending is None:
        return redirect(login_route)

    form = LoginVerificationForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        if verify(request, user, form.factor_data(), expected_factor=factor.pk):
            request.session.pop(PENDING_LOGIN, None)
            login(request, user, backend=pending['backend'])
            return redirect(pending['next'])
        form.add_error('password', 'That verification did not work. Try again with your enrolled method or an unused recovery code.')

    return render(request, 'registration/login_verification.html', {
        'form': form,
        'webauthn_available': factor.method == SecondFactor.Method.WEBAUTHN and relying_party(request) is not None,
        'login_route': login_route,
    })

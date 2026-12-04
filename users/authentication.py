from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from rest_framework.authentication import BasicAuthentication
from rest_framework.exceptions import AuthenticationFailed, Throttled

from .models import SecondFactor
from .password_attempts import PasswordAttemptsExceeded, release, reserve
from .second_factor import verify


class AccountBasicAuthentication(BasicAuthentication):
    def authenticate_credentials(self, userid, password, request=None):
        try:
            counter = reserve(request) if request is not None else None
        except PasswordAttemptsExceeded as error:
            raise Throttled(wait=error.wait) from error

        user, auth = super().authenticate_credentials(userid, password, request)
        release(counter)
        if SecondFactor.objects.filter(user=user).exists():
            raise AuthenticationFailed('Use an OAuth2 access token for this account.')
        return user, auth


class PasswordlessAuthenticationBackend(ModelBackend):
    def authenticate(self, request, username, webauthn_response):
        if request is None or not username or not webauthn_response:
            return None
        user = get_user_model()._default_manager.filter(username=username, is_active=True).first()
        if user and verify(request, user, {'webauthn_response': webauthn_response}, purpose='passwordless'):
            return user
        return None

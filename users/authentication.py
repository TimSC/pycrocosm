from rest_framework.authentication import BasicAuthentication
from rest_framework.exceptions import AuthenticationFailed, Throttled

from .models import SecondFactor
from .password_attempts import PasswordAttemptsExceeded, release, reserve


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

from rest_framework.authentication import BasicAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import TOTPDevice


class AccountBasicAuthentication(BasicAuthentication):
    def authenticate_credentials(self, userid, password, request=None):
        user, auth = super().authenticate_credentials(userid, password, request)
        if TOTPDevice.objects.filter(user=user).exists():
            raise AuthenticationFailed('Use an OAuth2 access token for this account.')
        return user, auth

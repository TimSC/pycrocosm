from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm, UsernameField

from .second_factor import verify
from .webauthn import relying_party


def code_field():
    return forms.CharField(
        label='Authenticator code',
        required=False,
        widget=forms.TextInput(attrs={
            'inputmode': 'numeric',
            'autocomplete': 'one-time-code',
        }),
    )


class SecondFactorAuthenticationForm(AuthenticationForm):
    totp_code = code_field()
    recovery_code = forms.CharField(
        required=False, max_length=64, label='Recovery code',
        widget=forms.PasswordInput(attrs={'autocomplete': 'off'}),
    )
    webauthn_response = forms.CharField(required=False, max_length=16384, widget=forms.HiddenInput)

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        self.passwordless = self.data.get('passwordless') == '1'
        if self.passwordless:
            self.fields['password'].required = False

    @property
    def webauthn_available(self):
        return relying_party(self.request) is not None

    def clean(self):
        if self.passwordless:
            self.user_cache = authenticate(
                self.request, username=self.cleaned_data.get('username'),
                webauthn_response=self.cleaned_data.get('webauthn_response'),
            )
            if self.user_cache is None:
                raise forms.ValidationError('Could not sign in without a password. Check your username and key.')
            self.confirm_login_allowed(self.user_cache)
            return self.cleaned_data

        cleaned_data = super().clean()
        user = self.get_user()
        if user is not None and not verify(self.request, user, cleaned_data):
            raise forms.ValidationError(
                'Verify with your enrolled authenticator or enter an unused recovery code.'
            )
        return cleaned_data


class AdminSecondFactorAuthenticationForm(SecondFactorAuthenticationForm, AdminAuthenticationForm):
    pass


class SecondFactorSettingsForm(forms.Form):
    password = forms.CharField(label='Current password', strip=False, widget=forms.PasswordInput)
    totp_code = code_field()
    webauthn_response = forms.CharField(required=False, max_length=16384, widget=forms.HiddenInput)


class PasswordlessOptionsForm(forms.Form):
    username = UsernameField(max_length=150)

from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm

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
    webauthn_response = forms.CharField(required=False, max_length=16384, widget=forms.HiddenInput)

    @property
    def webauthn_available(self):
        return relying_party(self.request) is not None

    def clean(self):
        cleaned_data = super().clean()
        user = self.get_user()
        if user is not None and not verify(self.request, user, cleaned_data):
            raise forms.ValidationError(
                'Use your enrolled security key or passkey, or enter a current, unused authenticator code.'
            )
        return cleaned_data


class AdminSecondFactorAuthenticationForm(SecondFactorAuthenticationForm, AdminAuthenticationForm):
    pass


class SecondFactorSettingsForm(forms.Form):
    password = forms.CharField(label='Current password', strip=False, widget=forms.PasswordInput)
    totp_code = code_field()
    webauthn_response = forms.CharField(required=False, max_length=16384, widget=forms.HiddenInput)

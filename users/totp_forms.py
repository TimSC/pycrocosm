from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm

from .totp import verify


def code_field(*, required=True):
    return forms.CharField(
        label='Authenticator code',
        required=required,
        widget=forms.TextInput(attrs={
            'inputmode': 'numeric',
            'autocomplete': 'one-time-code',
        }),
    )


class TOTPAuthenticationForm(AuthenticationForm):
    totp_code = code_field(required=False)

    def clean(self):
        cleaned_data = super().clean()
        user = self.get_user()
        if user is not None and not verify(user, cleaned_data.get('totp_code', '')):
            self.add_error('totp_code', 'Enter a current, unused code and try again.')
        return cleaned_data


class AdminTOTPAuthenticationForm(TOTPAuthenticationForm, AdminAuthenticationForm):
    pass


class TOTPSettingsForm(forms.Form):
    password = forms.CharField(label='Current password', strip=False, widget=forms.PasswordInput)
    totp_code = code_field()

import base64
import time
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase
from rest_framework.exceptions import AuthenticationFailed
from segno import make_qr

from .authentication import AccountBasicAuthentication
from .models import SecondFactor
from .totp import code_for_step, matching_step


class TOTPTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.password = 'example password'
        self.user = User.objects.create_user('mapper', password=self.password, is_staff=True)
        self.credentials = {'username': self.user.username, 'password': self.password}
        self.secret = base64.b32encode(b'12345678901234567890').decode('ascii')
        self.step = int(time.time()) // 30

    def test_standard_vector_and_replay(self):
        self.assertEqual(code_for_step(self.secret, 1), '287082')
        self.assertEqual(matching_step(self.secret, '287082', 59), 1)
        self.assertIsNone(matching_step(self.secret, '287082', 59, last_step=1))

    def test_enrollment_shows_a_local_qr_for_the_same_pending_secret_as_manual_setup(self):
        self.user.username = 'mapper+east@example.org'
        self.user.save(update_fields=['username'])
        self.client.force_login(self.user)
        path = '/accounts/two-factor/'

        with patch('users.totp.segno.make_qr', wraps=make_qr) as make:
            response = self.client.get(path)
        secret = response.context['secret']
        make.assert_called_once_with(
            'otpauth://totp/Pycrocosm:mapper%2Beast%40example.org'
            f'?secret={secret}&issuer=Pycrocosm&algorithm=SHA1&digits=6&period=30'
        )
        qr = response.context['totp_qr']
        self.assertContains(response, f'src="{qr}"')
        image = base64.b64decode(qr.removeprefix('data:image/png;base64,'))
        self.assertTrue(image.startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertContains(response, secret)
        self.assertIn('no-store', response['Cache-Control'])

        SecondFactor.objects.create(user=self.user, secret=secret)
        self.assertNotContains(self.client.get(path), 'data:image/png;base64,')

    def test_enrollment_and_disable_require_current_password_and_code(self):
        self.client.force_login(self.user)
        response = self.client.get('/accounts/two-factor/')
        secret = response.context['secret']
        code = code_for_step(secret, self.step)
        settings_data = {'action': 'enable', 'totp_code': code, 'password': 'wrong'}
        self.client.post('/accounts/two-factor/', settings_data)
        self.assertFalse(SecondFactor.objects.filter(user=self.user).exists())

        settings_data['password'] = self.password
        with patch('users.second_factor_views.time.time', return_value=self.step * 30):
            response = self.client.post('/accounts/two-factor/', settings_data)
            self.assertTemplateUsed(response, 'registration/recovery_codes.html')
            self.assertEqual(len(response.context['codes']), 10)
            settings_data['action'] = 'disable'
            self.client.post('/accounts/two-factor/', settings_data)
            self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())

        settings_data['totp_code'] = code_for_step(secret, self.step + 1)
        with patch('users.totp.time.time', return_value=(self.step + 1) * 30):
            self.client.post('/accounts/two-factor/', settings_data)
        self.assertFalse(SecondFactor.objects.filter(user=self.user).exists())

    def test_login_and_admin_enforce_totp_and_share_replay_protection(self):
        response = Client().post('/accounts/login/', self.credentials)
        self.assertRedirects(response, '/', fetch_redirect_response=False)
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        login = Client()
        admin = Client()
        code = code_for_step(self.secret, self.step)
        with patch('users.totp.time.time', return_value=self.step * 30):
            for client, path in ((login, '/accounts/login/'), (admin, '/admin/login/')):
                self.assertNotContains(client.get(path), 'Authenticator or recovery code')
                response = client.post(path, {**self.credentials, 'next': '/accounts/two-factor/'})
                self.assertRedirects(response, path + 'verify/', fetch_redirect_response=False)
                self.assertNotIn('_auth_user_id', client.session)
                page = client.get(response['Location'])
                self.assertContains(page, 'Authenticator or recovery code')
                self.assertContains(page, 'name="password"')
                self.assertNotContains(page, 'name="username"')

            self.assertRedirects(login.post('/accounts/login/verify/', {'password': code}),
                                 '/accounts/two-factor/', fetch_redirect_response=False)
            self.assertEqual(admin.post('/admin/login/verify/', {'password': code}).status_code, 200)
            self.assertRedirects(admin.post('/admin/login/verify/', {
                'password': code_for_step(self.secret, self.step + 1),
            }), '/accounts/two-factor/', fetch_redirect_response=False)

    def test_verification_without_current_password_step_cannot_log_in(self):
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        path = '/accounts/login/verify/'
        data = {'password': code_for_step(self.secret, self.step)}
        self.assertRedirects(self.client.post(path, data), '/accounts/login/', fetch_redirect_response=False)
        self.client.post('/accounts/login/', self.credentials)
        self.assertRedirects(self.client.post('/admin/login/verify/', data), '/admin/login/', fetch_redirect_response=False)
        now = time.time()
        with patch('users.login.time.time', return_value=now + 301):
            self.assertRedirects(self.client.post(path, data), '/accounts/login/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_password_change_invalidates_pending_verification(self):
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        self.client.post('/accounts/login/', self.credentials)
        self.user.set_password('different password')
        self.user.save()
        response = self.client.post('/accounts/login/verify/', {
            'password': code_for_step(self.secret, self.step),
        })
        self.assertRedirects(response, '/accounts/login/', fetch_redirect_response=False)

    def test_device_throttles_failures_across_clients(self):
        device = SecondFactor.objects.create(user=self.user, secret=self.secret)
        with patch('users.totp.time.time', return_value=self.step * 30):
            valid = code_for_step(self.secret, self.step)
            bad = f'{(int(valid) + 1) % 1_000_000:06d}'
            for i in range(5):
                client = Client()
                address = f'192.0.2.{i+1}'
                client.post('/accounts/login/', self.credentials, REMOTE_ADDR=address)
                client.post('/accounts/login/verify/', {'password': bad}, REMOTE_ADDR=address)
            device.refresh_from_db()
            self.assertGreater(device.retry_at, self.step * 30)
            admin = Client()
            admin.post('/admin/login/', self.credentials)
            response = admin.post('/admin/login/verify/', {'password': valid})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', admin.session)

    def test_enrolled_user_cannot_use_basic_authentication(self):
        basic = AccountBasicAuthentication()
        self.assertEqual(basic.authenticate_credentials(self.user.username, self.password)[0], self.user)
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        with self.assertRaises(AuthenticationFailed):
            basic.authenticate_credentials(self.user.username, self.password)

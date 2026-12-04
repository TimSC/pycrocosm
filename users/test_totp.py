import base64
import time
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase
from rest_framework.exceptions import AuthenticationFailed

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
        self.assertEqual(Client().post('/accounts/login/', self.credentials).status_code, 302)
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        login = Client()
        admin = Client()
        code = code_for_step(self.secret, self.step)
        with patch('users.totp.time.time', return_value=self.step * 30):
            for client, path in ((login, '/accounts/login/'), (admin, '/admin/login/')):
                self.assertEqual(client.post(path, self.credentials).status_code, 200)
                self.assertNotIn('_auth_user_id', client.session)
            self.assertEqual(login.post('/accounts/login/', {
                **self.credentials, 'totp_code': code,
            }).status_code, 302)
            self.assertEqual(admin.post('/admin/login/', {
                **self.credentials, 'totp_code': code,
            }).status_code, 200)
            self.assertEqual(admin.post('/admin/login/', {
                **self.credentials, 'totp_code': code_for_step(self.secret, self.step + 1),
            }).status_code, 302)

    def test_device_throttles_failures_across_clients(self):
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        with patch('users.totp.time.time', return_value=self.step * 30):
            for i in range(5):
                Client().post('/accounts/login/', self.credentials, REMOTE_ADDR=f'192.0.2.{i+1}')
            response = Client().post('/admin/login/', {
                **self.credentials, 'totp_code': code_for_step(self.secret, self.step),
            })
        self.assertEqual(response.status_code, 200)

    def test_enrolled_user_cannot_use_basic_authentication(self):
        basic = AccountBasicAuthentication()
        self.assertEqual(basic.authenticate_credentials(self.user.username, self.password)[0], self.user)
        SecondFactor.objects.create(user=self.user, secret=self.secret)
        with self.assertRaises(AuthenticationFailed):
            basic.authenticate_credentials(self.user.username, self.password)

import time
from io import StringIO

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings

from .models import SecondFactor
from .recovery_codes import code_hash, enroll
from .totp import code_for_step


@override_settings(
    LOGIN_RATE_LIMIT_REQUESTS=30,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
)
class RecoveryCodeTestCase(TestCase):
    def setUp(self):
        self.password = 'example password'
        self.user = User.objects.create_user('mapper', email='mapper@example.com', password=self.password, is_staff=True)
        self.codes = enroll(self.user, secret='A' * 32)
        self.factor = SecondFactor.objects.get(user=self.user)
        self.credentials = {'username': self.user.username, 'password': self.password}

    def test_codes_require_password_are_single_use_and_allow_self_service_recovery(self):
        code = self.codes[0]
        self.assertIn(code_hash(code), self.factor.recovery_code_hashes)
        self.assertNotIn(code, self.factor.recovery_code_hashes)

        data = {'password': code}
        path = '/accounts/login/'
        verification = path + 'verify/'
        self.assertEqual(Client().post(path, {**self.credentials, 'password': 'wrong'}).status_code, 200)
        self.assertEqual(Client().post(path, {**self.credentials, 'password': ''}).status_code, 200)
        self.assertRedirects(Client().post(verification, data), path, fetch_redirect_response=False)

        client = Client()
        client.post(path, self.credentials)
        reused = Client()
        reused.post(path, self.credentials)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(client.post(verification, data).status_code, 302)
            self.assertEqual(reused.post(verification, data).status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertEqual(mail.outbox[0].subject, 'A recovery code was used')
        self.assertNotIn(code, mail.outbox[0].body)
        self.factor.refresh_from_db()
        self.assertNotIn(code_hash(code), self.factor.recovery_code_hashes)

        settings = '/accounts/two-factor/'
        self.assertContains(client.get(settings), 'Remove lost authenticator')
        self.assertNotContains(client.get(settings), self.codes[1])
        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(settings, {'password': self.password, 'action': 'recover'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, [self.user.email])
        self.assertEqual(mail.outbox[1].subject, 'Two-factor authentication was disabled')
        self.assertFalse(SecondFactor.objects.filter(user=self.user).exists())

    def test_ordinary_session_cannot_remove_factor_using_recovery_action(self):
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get('/accounts/two-factor/'), 'Remove lost authenticator')
        response = self.client.post('/accounts/two-factor/', {'password': self.password, 'action': 'recover'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())

    def test_regenerating_codes_requires_authenticator_and_invalidates_old_codes(self):
        self.client.force_login(self.user)
        path = '/accounts/two-factor/'
        data = {'password': self.password, 'action': 'recovery-codes'}
        self.assertNotContains(self.client.post(path, data), 'Save your recovery codes')

        data['totp_code'] = code_for_step(self.factor.secret, int(time.time()) // 30)
        response = self.client.post(path, data)
        self.assertTemplateUsed(response, 'registration/recovery_codes.html')
        self.assertIn('no-store', response['Cache-Control'])
        new_code = response.context['codes'][0]
        self.assertNotContains(self.client.get(path), new_code)
        login = Client()
        login.post('/accounts/login/', self.credentials)
        self.assertEqual(login.post('/accounts/login/verify/', {'password': self.codes[0]}).status_code, 200)
        self.assertEqual(login.post('/accounts/login/verify/', {'password': new_code}).status_code, 302)

    def test_superuser_can_remove_factor_without_seeing_secrets(self):
        admin = User.objects.create_superuser('root', password='example password')
        self.client.force_login(admin)
        change_path = f'/admin/auth/user/{self.user.pk}/change/'
        disable_path = f'/admin/auth/user/{self.user.pk}/disable-two-factor/'
        self.assertContains(self.client.get(change_path), disable_path)

        response = self.client.get(disable_path)
        self.assertContains(response, 'Disable two-factor authentication')
        self.assertNotContains(response, self.factor.secret)
        self.assertNotContains(response, self.factor.recovery_code_hashes[0])
        self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())

        self.assertEqual(self.client.post(disable_path, {'factor': self.factor.pk + 1}).status_code, 200)
        self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(disable_path, {'factor': self.factor.pk})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertEqual(mail.outbox[0].subject, 'Two-factor authentication was disabled')
        self.assertRedirects(response, change_path, fetch_redirect_response=False)
        self.assertFalse(SecondFactor.objects.filter(user=self.user).exists())

    def test_staff_cannot_remove_factor_with_forged_request(self):
        staff = User.objects.create_user('staff', password='example password', is_staff=True)
        staff.user_permissions.set(Permission.objects.filter(codename__in=['change_user', 'delete_secondfactor']))
        self.client.force_login(staff)

        change_path = f'/admin/auth/user/{self.user.pk}/change/'
        disable_path = f'/admin/auth/user/{self.user.pk}/disable-two-factor/'
        self.assertNotContains(self.client.get(change_path), disable_path)
        self.assertEqual(self.client.post(disable_path, {'factor': self.factor.pk}).status_code, 403)
        self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())


    def test_command_disables_only_the_named_account_and_notifies_once(self):
        other = User.objects.create_user('other')
        enroll(other, secret='B' * 32)
        out = StringIO()

        with self.captureOnCommitCallbacks(execute=True):
            call_command('disable_2fa', self.user.username, stdout=out)
            call_command('disable_2fa', self.user.username, stdout=out)

        self.assertIn("Disabled two-factor authentication for 'mapper'.", out.getvalue())
        self.assertIn("already disabled", out.getvalue())
        self.assertFalse(SecondFactor.objects.filter(user=self.user).exists())
        self.assertTrue(SecondFactor.objects.filter(user=other).exists())
        self.assertEqual([message.to for message in mail.outbox], [[self.user.email]])

    def test_command_rejects_an_unknown_username(self):
        with self.assertRaisesMessage(CommandError, "No user with username 'missing'."):
            call_command('disable_2fa', 'missing')
        self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())

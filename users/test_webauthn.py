import hashlib
import json

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth.models import User
from django.core.cache import cache
from django.template.loader import render_to_string
from django.test import Client, TestCase, override_settings
from webauthn.helpers import bytes_to_base64url

from .models import SecondFactor


@override_settings(WEBAUTHN_ORIGIN='https://testserver')
class WebAuthnTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.password = 'example password'
        self.user = User.objects.create_user('mapper', password=self.password, is_staff=True)
        self.credentials = {'username': self.user.username, 'password': self.password}
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = b'test credential'
        self.settings_data = {'password': self.password}
        self.client.force_login(self.user)

    def credential(self, options, *, registration=False, origin='https://testserver', verified=False):
        client_data = json.dumps({
            'type': 'webauthn.create' if registration else 'webauthn.get',
            'challenge': options['challenge'],
            'origin': origin,
        }).encode()
        rp_hash = hashlib.sha256(b'testserver').digest()
        if registration:
            public_key = self.key.public_key().public_numbers()
            cose_key = cbor2.dumps({
                1: 2, 3: -7, -1: 1,
                -2: public_key.x.to_bytes(32, 'big'),
                -3: public_key.y.to_bytes(32, 'big'),
            })
            auth_data = (
                rp_hash + b'\x41' + bytes(4) + bytes(16)
                + len(self.credential_id).to_bytes(2, 'big') + self.credential_id + cose_key
            )
            response = {'attestationObject': bytes_to_base64url(cbor2.dumps({
                'fmt': 'none', 'attStmt': {}, 'authData': auth_data,
            }))}
        else:
            # A passkey can report a zero counter on every assertion.
            flags = b'\x05' if verified else b'\x01'
            auth_data = rp_hash + flags + bytes(4)
            signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(),
                                      ec.ECDSA(hashes.SHA256()))
            response = {
                'authenticatorData': bytes_to_base64url(auth_data),
                'signature': bytes_to_base64url(signature),
            }
        response['clientDataJSON'] = bytes_to_base64url(client_data)
        credential_id = bytes_to_base64url(self.credential_id)
        return json.dumps({
            'id': credential_id, 'rawId': credential_id, 'type': 'public-key', 'response': response,
        })

    def settings_options(self, action):
        return self.client.post('/accounts/two-factor/options/', {
            **self.settings_data, 'action': action,
        }, secure=True)

    def enroll(self, kind):
        options = self.settings_options(kind).json()
        response = self.client.post('/accounts/two-factor/', {
            **self.settings_data, 'action': 'register',
            'webauthn_response': self.credential(options, registration=True),
        }, secure=True)
        self.assertTemplateUsed(response, 'registration/recovery_codes.html')
        self.assertEqual(len(response.context['codes']), 10)
        self.assertEqual(SecondFactor.objects.get(user=self.user).method, SecondFactor.Method.WEBAUTHN)
        return options

    def login_options(self, client):
        return client.post('/accounts/login/key-options/', secure=True).json()

    def test_enrollment_warns_when_webauthn_origin_is_unset(self):
        path = '/accounts/two-factor/'
        with self.settings(WEBAUTHN_ORIGIN=''):
            response = self.client.get(path, secure=True)
            self.assertContains(response, 'WEBAUTHN_ORIGIN')
            self.assertContains(response, 'Enable authenticator app')
            self.assertNotContains(response, 'Add passkey')

        response = self.client.get(path, secure=True)
        self.assertNotContains(response, 'WEBAUTHN_ORIGIN')
        self.assertContains(response, 'Add passkey')

        with self.settings(WEBAUTHN_ORIGIN='example.org'):
            response = self.client.get(path, secure=True)
            self.assertContains(response, 'full HTTPS origin')
            self.assertNotContains(response, 'Add passkey')

        response = self.client.get(path)
        self.assertContains(response, 'full HTTPS origin')
        self.assertNotContains(response, 'Add passkey')

    def test_opt_in_is_linked_from_home_and_password_only_login_works(self):
        self.assertIn('/accounts/two-factor/', render_to_string('frontpage/index.html', {'user': self.user}))
        for path in ('/accounts/login/', '/admin/login/'):
            client = Client()
            self.assertNotContains(client.get(path, secure=True), 'Add passkey')
            self.assertEqual(client.post(path, self.credentials, secure=True).status_code, 302)
        self.assertFalse(SecondFactor.objects.exists())

    def test_passkey_login_checks_challenge_session_origin_and_replay(self):
        options = self.enroll('passkey')
        self.assertEqual(options['authenticatorSelection']['residentKey'], 'required')
        login = Client()
        path = '/accounts/login/'
        response = login.post(path, self.credentials, secure=True)
        self.assertRedirects(response, path + 'verify/', fetch_redirect_response=False)
        path = response['Location']
        self.assertContains(login.get(path, secure=True), 'Use security key or passkey')
        options = self.login_options(login)
        self.assertEqual(options['allowCredentials'][0]['id'], bytes_to_base64url(self.credential_id))

        assertion = self.credential(options)
        other_session = Client()
        self.assertRedirects(other_session.post(path, {
            'webauthn_response': assertion,
        }, secure=True), '/accounts/login/', fetch_redirect_response=False)

        self.assertEqual(login.post(path, {
            'webauthn_response': self.credential(options, origin='https://elsewhere.example'),
        }, secure=True).status_code, 200)

        options = self.login_options(login)
        data = {'webauthn_response': self.credential(options)}
        copied_session = Client()
        copied_session.cookies.update(login.cookies)
        self.assertEqual(login.post(path, data, secure=True).status_code, 302)
        replay = copied_session.post(path, data, secure=True)
        self.assertIn(replay.status_code, (200, 302))
        self.assertNotIn('_auth_user_id', copied_session.session)

    def test_security_key_admin_login_and_removal(self):
        options = self.enroll('security-key')
        self.assertEqual(options['authenticatorSelection']['residentKey'], 'discouraged')
        admin = Client()
        path = '/admin/login/'
        response = admin.post(path, self.credentials, secure=True)
        self.assertRedirects(response, path + 'verify/', fetch_redirect_response=False)
        options = self.login_options(admin)
        self.assertRedirects(admin.post(response['Location'], {
            'webauthn_response': self.credential(options),
        }, secure=True), '/admin/', fetch_redirect_response=False)

        self.client.post('/accounts/two-factor/', {**self.settings_data, 'action': 'disable'}, secure=True)
        self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())
        options = self.settings_options('disable').json()
        self.assertEqual(self.client.post('/accounts/two-factor/', {
            **self.settings_data, 'action': 'disable', 'webauthn_response': self.credential(options),
        }, secure=True).status_code, 302)
        self.assertFalse(SecondFactor.objects.filter(user=self.user).exists())

    def test_a_second_method_cannot_replace_a_totp_enrollment(self):
        options = self.settings_options('passkey').json()
        device = SecondFactor.objects.create(user=self.user, secret='A' * 32)
        self.assertEqual(self.settings_options('passkey').status_code, 400)
        self.client.post('/accounts/two-factor/', {
            **self.settings_data, 'action': 'register',
            'webauthn_response': self.credential(options, registration=True),
        }, secure=True)
        self.assertEqual(SecondFactor.objects.get(user=self.user), device)
        device.refresh_from_db()
        self.assertEqual(device.method, SecondFactor.Method.TOTP)


    def set_passwordless(self, action, *, verified):
        options = self.settings_options(action).json()
        response = self.client.post('/accounts/two-factor/', {
            **self.settings_data, 'action': action,
            'webauthn_response': self.credential(options, verified=verified),
        }, secure=True)
        return options, response

    def passwordless_options(self, client):
        return client.post('/accounts/login/key-options/', {
            'username': self.user.username, 'action': 'passwordless',
        }, secure=True).json()

    def passwordless_data(self, options, *, verified):
        return {
            'username': self.user.username, 'passwordless': '1',
            'webauthn_response': self.credential(options, verified=verified),
        }

    @override_settings(LOGIN_RATE_LIMIT_REQUESTS=30)
    def test_eligible_user_can_enable_and_disable_passwordless_sign_in(self):
        self.enroll('security-key')
        login = Client()
        path = '/accounts/login/'
        self.assertContains(self.client.get('/accounts/two-factor/', secure=True), 'Allow passwordless sign-in')
        disabled_options = self.passwordless_options(login)
        self.assertEqual(login.post(path, self.passwordless_data(
            disabled_options, verified=True,
        ), secure=True).status_code, 200)

        options, response = self.set_passwordless('enable-passwordless', verified=False)
        self.assertEqual(options['userVerification'], 'required')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SecondFactor.objects.get(user=self.user).passwordless)

        _, response = self.set_passwordless('enable-passwordless', verified=True)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(SecondFactor.objects.get(user=self.user).passwordless)

        options = self.passwordless_options(login)
        self.assertEqual(options['userVerification'], 'required')
        self.assertEqual(login.post(path, self.passwordless_data(
            options, verified=False,
        ), secure=True).status_code, 200)

        options = self.passwordless_options(login)
        data = self.passwordless_data(options, verified=True)
        copied_session = Client()
        copied_session.cookies.update(login.cookies)
        self.assertEqual(login.post(path, data, secure=True).status_code, 302)
        self.assertEqual(int(login.session['_auth_user_id']), self.user.pk)
        self.assertEqual(copied_session.post(path, data, secure=True).status_code, 200)

        admin = Client()
        options = self.passwordless_options(admin)
        self.assertEqual(admin.post('/admin/login/', self.passwordless_data(
            options, verified=True,
        ), secure=True).status_code, 302)

        pending = Client()
        options = self.passwordless_options(pending)
        _, response = self.set_passwordless('disable-passwordless', verified=False)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(SecondFactor.objects.get(user=self.user).passwordless)
        self.assertEqual(pending.post(path, self.passwordless_data(
            options, verified=True,
        ), secure=True).status_code, 200)

        ordinary = Client()
        response = ordinary.post(path, self.credentials, secure=True)
        self.assertRedirects(response, path + 'verify/', fetch_redirect_response=False)
        options = self.login_options(ordinary)
        self.assertEqual(ordinary.post(response['Location'], {
            'webauthn_response': self.credential(options),
        }, secure=True).status_code, 302)

    def test_passwordless_challenge_does_not_replace_another_sessions_challenge(self):
        self.enroll('passkey')
        self.set_passwordless('enable-passwordless', verified=True)
        legit = Client()
        options = self.passwordless_options(legit)
        self.passwordless_options(Client())
        response = legit.post('/accounts/login/', self.passwordless_data(options, verified=True), secure=True)
        self.assertEqual(response.status_code, 302)

from base64 import b64encode
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.template.loader import render_to_string
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, Throttled

from users.authentication import AccountBasicAuthentication
from users.models import SecondFactor


@override_settings(LOGIN_RATE_LIMIT_REQUESTS=1, LOGIN_RATE_LIMIT_WINDOW_SECONDS=60)
class LoginRateLimitTestCase(TestCase):
	def setUp(self):
		self.password = "glass onion"
		self.user = User.objects.create_user("john", "john@example.com", self.password, is_staff=True)
		self.wrong_password = {"username": self.user.username, "password": "wrong password"}

	def test_admin_and_account_login_share_the_limit(self):
		first = Client().post("/accounts/login/", self.wrong_password)
		second = Client().post("/admin/login/", self.wrong_password)

		self.assertEqual(first.status_code, 200)
		self.assertEqual(second.status_code, 429)
		self.assertGreater(int(second["Retry-After"]), 0)
		self.assertEqual(Client().get("/admin/login/").status_code, 200)
		self.assertEqual(Client().post("/accounts/login/", self.wrong_password,
			REMOTE_ADDR="192.0.2.1").status_code, 200)

	def test_webauthn_options_share_the_limit(self):
		Client().post("/admin/login/", self.wrong_password)
		response = Client().post("/accounts/login/key-options/", self.wrong_password)
		self.assertEqual(response.status_code, 429)

	def test_successful_basic_requests_leave_room_for_future_requests(self):
		auth = AccountBasicAuthentication()
		request = RequestFactory().get("/api/")
		for _ in range(3):
			self.assertEqual(auth.authenticate_credentials(
				self.user.username, self.password, request)[0], self.user)

		with self.assertRaises(AuthenticationFailed):
			auth.authenticate_credentials(self.user.username, "wrong password", request)
		with self.assertRaises(Throttled):
			auth.authenticate_credentials(self.user.username, self.password, request)
		self.assertEqual(Client().post("/accounts/login/", self.wrong_password).status_code, 429)

	def test_api_uses_account_basic_authentication(self):
		path = "/api/0.6/user/details"
		credentials = b64encode(f"{self.user.username}:{self.password}".encode()).decode()
		headers = {"HTTP_AUTHORIZATION": f"Basic {credentials}"}
		self.assertEqual(Client().get(path, secure=True, **headers).status_code, 200)
		SecondFactor.objects.create(user=self.user, secret="A" * 32)
		self.assertEqual(Client().get(path, secure=True, **headers).status_code, 403)

	def test_attempt_allowance_resets_after_the_window(self):
		client = Client()
		now = timezone.now()
		with patch("users.password_attempts.timezone.now", return_value=now):
			self.assertEqual(client.post("/accounts/login/", self.wrong_password).status_code, 200)
			self.assertEqual(client.post("/accounts/login/", self.wrong_password).status_code, 429)
		with patch("users.password_attempts.timezone.now", return_value=now + timedelta(seconds=60)):
			self.assertEqual(client.post("/accounts/login/", self.wrong_password).status_code, 200)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountRecoveryAndLogoutTestCase(TestCase):
	def setUp(self):
		self.user = User.objects.create_user("mapper", "mapper@example.com", "previous safe password")

	def test_reset_changes_password_and_reaches_completion_without_disabling_2fa(self):
		SecondFactor.objects.create(user=self.user, secret="A" * 32)
		response = self.client.post(reverse("accounts:password_reset"), {"email": self.user.email}, secure=True)
		self.assertRedirects(response, reverse("password_reset_done"), fetch_redirect_response=False)
		self.assertEqual(len(mail.outbox), 1)
		self.assertEqual(mail.outbox[0].to, [self.user.email])

		link = urlsplit(mail.outbox[0].body.splitlines()[1])
		self.assertEqual(link.scheme, "https")
		form_path = self.client.get(link.path, secure=True)["Location"]
		new_password = "fresh plural moss 79"
		response = self.client.post(form_path, {
			"new_password1": new_password, "new_password2": new_password,
		}, secure=True)
		self.assertRedirects(response, reverse("accounts:password_reset_complete"))
		self.assertContains(self.client.get(response["Location"], secure=True), "The password has been changed!")
		self.user.refresh_from_db()
		self.assertTrue(self.user.check_password(new_password))
		self.assertTrue(SecondFactor.objects.filter(user=self.user).exists())
		self.assertNotIn("_auth_user_id", self.client.session)
		self.assertContains(Client().get(link.path, secure=True), "Password reset failed")

	def test_front_page_logout_uses_csrf_protected_post(self):
		client = Client(enforce_csrf_checks=True)
		client.force_login(self.user)
		url = reverse("accounts:logout")
		page = client.get(reverse("accounts:login"))
		html = render_to_string("frontpage/index.html", request=page.wsgi_request)
		self.assertIn(f'action="{url}" method="post"', html)
		self.assertIn('name="csrfmiddlewaretoken"', html)
		self.assertEqual(client.get(url).status_code, 405)
		self.assertEqual(client.post(url).status_code, 403)

		response = client.post(url, {"csrfmiddlewaretoken": page.cookies["csrftoken"].value})
		self.assertContains(response, "Logged out")
		self.assertNotIn("_auth_user_id", client.session)

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, Throttled

from users.authentication import AccountBasicAuthentication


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

	def test_attempt_allowance_resets_after_the_window(self):
		client = Client()
		now = timezone.now()
		with patch("users.password_attempts.timezone.now", return_value=now):
			self.assertEqual(client.post("/accounts/login/", self.wrong_password).status_code, 200)
			self.assertEqual(client.post("/accounts/login/", self.wrong_password).status_code, 429)
		with patch("users.password_attempts.timezone.now", return_value=now + timedelta(seconds=60)):
			self.assertEqual(client.post("/accounts/login/", self.wrong_password).status_code, 200)

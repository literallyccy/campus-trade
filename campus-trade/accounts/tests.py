import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

User = get_user_model()

PASSWORD = "Correct-Pass-123"
ERROR_ITEM = re.compile(rb'class="errorlist[^"]*"[^>]*>\s*<li>(.*?)</li>', re.S)


class LoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="buyer_a", password=PASSWORD)
        self.login_url = reverse("accounts:login")

    def login(self, username, password, **extra):
        return self.client.post(self.login_url, {"username": username, "password": password, **extra})

    def test_get_login_page_renders_form_with_csrf_token(self):
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')

    def test_login_success_sets_session_and_redirects_to_next(self):
        response = self.client.post(
            self.login_url + "?next=/health/", {"username": "buyer_a", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/health/")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_login_success_without_next_uses_default_redirect(self):
        response = self.login("buyer_a", PASSWORD)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/")

    def test_wrong_password_and_unknown_user_get_identical_generic_error(self):
        wrong_password = self.login("buyer_a", "Wrong-Pass-456")
        unknown_user = self.login("ghost_user", PASSWORD)
        self.assertEqual(wrong_password.status_code, 200)
        self.assertEqual(unknown_user.status_code, 200)

        error_wrong = ERROR_ITEM.search(wrong_password.content)
        error_unknown = ERROR_ITEM.search(unknown_user.content)
        self.assertIsNotNone(error_wrong, "错误密码应显示表单错误")
        self.assertIsNotNone(error_unknown, "不存在的用户应显示表单错误")
        self.assertEqual(error_wrong.group(1), error_unknown.group(1))
        self.assertNotIn(b"ghost_user", error_unknown.group(1))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_external_next_is_ignored(self):
        # 开放重定向防护：站外 next 不得成为跳转目标（框架内置 url_has_allowed_host_and_scheme）。
        response = self.client.post(
            self.login_url + "?next=https://evil.example/", {"username": "buyer_a", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/")

    def test_post_without_csrf_token_is_rejected(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(self.login_url, {"username": "buyer_a", "password": PASSWORD})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("_auth_user_id", client.session)

    def test_session_cookie_is_httponly_and_samesite_lax(self):
        response = self.login("buyer_a", PASSWORD)
        cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")

    def test_authenticated_user_visiting_login_is_redirected(self):
        self.client.force_login(self.user)
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/")

    def test_logout_via_post_invalidates_session(self):
        self.client.force_login(self.user)
        self.assertIn("_auth_user_id", self.client.session)
        response = self.client.post(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        # 登出后访问登录页应正常显示表单，而不是被重定向。
        self.assertEqual(self.client.get(self.login_url).status_code, 200)

    def test_logout_via_get_is_not_allowed(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:logout"))
        self.assertIn(response.status_code, (403, 405))
        self.assertIn("_auth_user_id", self.client.session)

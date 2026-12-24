from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from core.models import AuditEvent
from orders.models import TopUp
from .models import Account, Membership


User = get_user_model()


class CredentialPageTests(TestCase):
    def test_registration_then_password_change(self):
        self.assertContains(self.client.get("/login/"), 'href="/register/"')
        self.assertContains(self.client.get("/register/"), 'name="password2"')
        password = "campus-check-91877"
        data = {"_html": "1", "username": "anne", "password1": password, "password2": password}
        invalid = self.client.post("/register/", {**data, "password2": "different"})
        self.assertTemplateUsed(invalid, "accounts/credentials.html")
        self.assertNotContains(invalid, password, status_code=400)
        self.assertFalse(User.objects.filter(username="anne").exists())
        self.assertRedirects(self.client.post("/register/", data), "/login/")
        self.assertTrue(self.client.login(username="anne", password=password))
        mine = self.client.get("/me/")
        self.assertContains(mine, 'href="/password/change/"')
        self.assertContains(mine, 'href="/me/wallet/"')
        self.assertContains(self.client.get("/password/change/"), 'name="old_password"')
        change = {"_html": "1", "old_password": password, "new_password1": "updated-Campus-31459",
                  "new_password2": "updated-Campus-31459"}
        invalid = self.client.post("/password/change/", {**change, "old_password": "wrong"})
        self.assertNotContains(invalid, change["new_password1"], status_code=400)
        self.assertRedirects(self.client.post("/password/change/", change), "/login/")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(self.client.login(username="anne", password=change["new_password1"]))

    def test_account_pages_require_login_and_private_registration(self):
        for path in ("/me/wallet/", "/password/change/"):
            self.assertRedirects(self.client.get(path), f"/login/?next={path}")
        self.client.force_login(User.objects.create_user("member"))
        self.assertRedirects(self.client.get("/register/"), "/me/")


@override_settings(ENABLE_DEMO_GATEWAY=True, IS_PRODUCTION=False, PAYMENT_GATEWAY_SECRET="test-wallet")
class WalletPageTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner")
        self.client.force_login(self.owner)
        self.url = reverse("accounts:wallet")
        self.data = {"request_id": str(uuid4()), "amount": "25.30"}

    def test_manual_confirmation_and_repeated_submissions(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'id="topup-form"')
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.data["request_id"] = str(response.context["form"]["request_id"].value())
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url, self.data), self.url)
        self.assertRedirects(self.client.post(self.url, {**self.data, "amount": "250"}), self.url)
        row = TopUp.objects.get()
        self.assertIsNone(row.credited_at)
        self.assertEqual(row.amount, Decimal("25.30"))
        confirm = reverse("accounts:confirm-credit", args=[row.pk])
        self.assertContains(self.client.get(self.url), confirm)
        self.assertEqual(self.client.get(confirm).status_code, 405)
        for _ in range(2):
            self.assertRedirects(self.client.post(confirm, {"amount": "250"}), self.url)
        self.assertEqual(Account.objects.get(user=self.owner).total, Decimal("25.30"))
        self.assertEqual(AuditEvent.objects.filter(action="topup.credit").count(), 1)
        self.assertNotContains(self.client.get(self.url), confirm)

    def test_disabled_gateway_and_readonly_account(self):
        self.client.post(self.url, self.data)
        confirm = reverse("accounts:confirm-credit", args=[TopUp.objects.get().pk])

        def check_read_only():
            page = self.client.get(self.url)
            self.assertNotContains(page, 'id="topup-form"')
            self.assertNotContains(page, confirm)
            self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
            self.assertEqual(self.client.post(confirm).status_code, 403)

        for flags in ({"IS_PRODUCTION": True}, {"ENABLE_DEMO_GATEWAY": False},
                      {"PAYMENT_GATEWAY_SECRET": ""}):
            with self.subTest(flags=flags), self.settings(**flags):
                check_read_only()
        Membership.objects.create(user=self.owner, role=Membership.Role.AUDITOR)
        check_read_only()
        self.assertIsNone(TopUp.objects.get().credited_at)

    def test_wallet_privacy_and_csrf(self):
        self.client.post(self.url, self.data)
        row = TopUp.objects.get()
        confirm = reverse("accounts:confirm-credit", args=[row.pk])
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.owner)
        self.assertEqual(browser.post(self.url, self.data).status_code, 403)
        self.assertEqual(browser.post(confirm).status_code, 403)
        self.client.force_login(User.objects.create_user("other"))
        self.assertNotContains(self.client.get(self.url), str(row.pk))
        for pk in (row.pk, uuid4()):
            self.assertEqual(self.client.post(reverse("accounts:confirm-credit", args=[pk])).status_code, 403)
        self.assertIsNone(TopUp.objects.get().credited_at)

    def test_invalid_amount_does_not_create_topup(self):
        for amount in ("0", "-1", "1.234", "100000000", "NaN"):
            with self.subTest(amount=amount):
                response = self.client.post(self.url, {**self.data, "amount": amount})
                self.assertIn("amount", response.context["form"].errors)
        self.assertFalse(TopUp.objects.exists())

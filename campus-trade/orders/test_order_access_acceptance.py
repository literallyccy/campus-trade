"""Independent HTTP response contract for ordinary test accounts (TC-03, TC-18)."""
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account
from catalog.models import Product
from orders.services.ordering import create_order


class OrderAccessAcceptanceTests(TestCase):
    def test_order_detail_response_by_role(self):
        users = get_user_model().objects
        buyer = users.create_user("access-buyer")
        seller = users.create_user("access-seller")
        member = users.create_user("access-member")
        Account.objects.create(user=buyer, available=100, total=100)
        product = Product.objects.create(title="Access fixture", seller=seller, price=60, condition="like_new")
        order = create_order(buyer=buyer, product_id=product.pk)
        existing = reverse("orders:order_detail", args=[order.pk])
        missing = reverse("orders:order_detail", args=[uuid4()])
        self.assertEqual(order.pk.version, 4)

        for role, actor in (("buyer", buyer), ("seller", seller)):
            self.client.force_login(actor)
            response = self.client.get(existing)
            self.assertEqual(response.status_code, 200)
            print(f"{role} GET {existing} -> {response.status_code}")

        self.client.force_login(member)
        for route in (existing, missing):
            response = self.client.get(route, HTTP_ACCEPT="application/json")
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response["Content-Type"], "application/json")
            self.assertEqual(response.json(), {"error": "forbidden"})
            self.assertTrue(self.client.cookies)
            print(
                f"GET {route}\nAccept: application/json\nCookie: [redacted synthetic session]\n"
                f"Status: {response.status_code}\nContent-Type: {response['Content-Type']}\n"
                f"Body: {response.content.decode('utf-8')}\n"
            )

        self.client.logout()
        anonymous = self.client.get(existing)
        self.assertEqual(anonymous.status_code, 401)
        print(f"anonymous GET {existing} -> {anonymous.status_code}")

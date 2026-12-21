"""编辑商品（FR-19）的测试：卖家本人限定、可编辑状态、快照不受影响。"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Membership
from catalog.models import Product
from orders.models import Order, OrderStatus

User = get_user_model()
PASSWORD = "Correct-Pass-123"


def make_user(username, campus=""):
    user = User.objects.create_user(username=username, password=PASSWORD)
    if campus:
        Membership.objects.create(user=user, role=Membership.Role.MEMBER, campus=campus)
    return user


def make_product(seller, **overrides):
    fields = {
        "seller": seller, "title": "机械键盘", "price": Decimal("30.00"),
        "condition": Product.Condition.LIKE_NEW, "description": "旧描述", "campus": "A",
    }
    fields.update(overrides)
    return Product.objects.create(**fields)


class ProductEditTests(TestCase):
    def setUp(self):
        self.seller = make_user("seller_a", campus="A")
        self.buyer = make_user("buyer_a", campus="A")
        self.product = make_product(self.seller)
        self.url = reverse("catalog:product-edit", args=[self.product.pk])
        self.valid = {
            "title": "机械键盘（降价）", "price": "45.00", "condition": "light_wear",
            "category": "computer", "description": "新描述",
        }

    def edit(self, user, data=None, client=None):
        client = client or self.client
        client.force_login(user)
        return client.post(self.url, {**self.valid, **(data or {})})

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/login/?next={self.url}")

    def test_only_seller_can_open_the_editor(self):
        self.client.force_login(self.seller)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "机械键盘")
        self.assertContains(response, f'action="{self.url}"')
        self.assertContains(response, "保存修改")
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.edit(self.buyer).status_code, 403)

    def test_seller_updates_fields_but_campus_stays(self):
        response = self.edit(self.seller, {"campus": "B"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("catalog:product-detail", args=[self.product.pk]))
        self.product.refresh_from_db()
        self.assertEqual(self.product.title, "机械键盘（降价）")
        self.assertEqual(self.product.price, Decimal("45.00"))
        self.assertEqual(self.product.description, "新描述")
        self.assertEqual(self.product.condition, "light_wear")
        self.assertEqual(self.product.category, "computer")
        self.assertEqual(self.product.campus, "A")
        self.assertEqual(self.product.seller, self.seller)
        self.assertEqual(self.product.status, Product.Status.ON_SALE)

    def test_price_change_does_not_touch_existing_order_snapshot(self):
        Order.objects.create(
            product=self.product, buyer=self.buyer, seller=self.seller,
            amount_snapshot=Decimal("30.00"), status=OrderStatus.CANCELLED,
        )

        self.assertEqual(self.edit(self.seller).status_code, 302)

        self.product.refresh_from_db()
        self.assertEqual(self.product.price, Decimal("45.00"))
        self.assertEqual(Order.objects.get().amount_snapshot, Decimal("30.00"))

    def test_products_with_a_live_order_cannot_be_edited(self):
        Order.objects.create(
            product=self.product, buyer=self.buyer, seller=self.seller,
            amount_snapshot=Decimal("30.00"),
        )
        self.client.force_login(self.seller)

        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertEqual(self.edit(self.seller).status_code, 409)
        self.product.refresh_from_db()
        self.assertEqual(self.product.title, "机械键盘")
        self.assertEqual(self.product.price, Decimal("30.00"))

    def test_dlisted_product_cannot_be_edited(self):
        self.product.status = Product.Status.DELISTED
        self.product.save(update_fields=["status"])
        self.client.force_login(self.seller)

        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertEqual(self.edit(self.seller).status_code, 409)

    def test_withdrawn_product_can_be_edited(self):
        self.product.status = Product.Status.WITHDRAWN
        self.product.save(update_fields=["status"])
        self.client.force_login(self.seller)

        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.edit(self.seller).status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, Product.Status.WITHDRAWN)

    def test_invalid_input_leaves_product_unchanged(self):
        for name, data in {"price": {"price": "abc"}, "title": {"title": ""}, "category": {"category": "nope"}}.items():
            with self.subTest(case=name):
                response = self.edit(self.seller, data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "errorlist")
        self.product.refresh_from_db()
        self.assertEqual((self.product.title, self.product.price), ("机械键盘", Decimal("30.00")))

    def test_photo_is_kept_when_no_new_photo_is_uploaded(self):
        self.product.photo = "products/existing.jpg"
        self.product.save(update_fields=["photo"])

        self.assertEqual(self.edit(self.seller).status_code, 302)

        self.product.refresh_from_db()
        self.assertEqual(self.product.photo.name, "products/existing.jpg")

    def test_edit_link_is_shown_only_to_the_seller_of_an_editable_product(self):
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(reverse("catalog:product-detail", args=[self.product.pk])), self.url)
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(reverse("catalog:product-detail", args=[self.product.pk])), self.url)
        self.product.status = Product.Status.DELISTED
        self.product.save(update_fields=["status"])
        self.client.force_login(self.seller)
        self.assertNotContains(self.client.get(reverse("catalog:product-detail", args=[self.product.pk])), self.url)

    def test_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.seller)

        self.assertEqual(self.edit(self.seller, client=client).status_code, 403)
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, Decimal("30.00"))

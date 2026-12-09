from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from catalog.models import Product

User = get_user_model()


def make_seller(username="seller_a"):
    return User.objects.create_user(username=username, password="test-pass-123")


def make_product(seller, **overrides):
    fields = {
        "seller": seller,
        "title": "机械键盘",
        "price": Decimal("30.00"),
        "condition": Product.Condition.LIKE_NEW,
    }
    fields.update(overrides)
    return Product.objects.create(**fields)


class ProductModelTests(TestCase):
    def test_defaults_and_str(self):
        product = make_product(make_seller())
        self.assertEqual(str(product), "机械键盘")
        self.assertEqual(product.status, Product.Status.ON_SALE)
        self.assertTrue(product.is_on_sale)
        self.assertEqual(product.price, Decimal("30.00"))
        self.assertIsNotNone(product.created_at)

    def test_price_zero_rejected_by_field_validation(self):
        product = Product(seller=make_seller(), title="x", price=Decimal("0"), condition=Product.Condition.NEW)
        with self.assertRaises(ValidationError) as ctx:
            product.full_clean()
        self.assertIn("price", ctx.exception.message_dict)

    def test_negative_price_rejected_by_db_constraint(self):
        seller = make_seller()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_product(seller, price=Decimal("-1.00"))

    def test_price_with_too_many_decimals_rejected(self):
        product = Product(seller=make_seller(), title="x", price=Decimal("1.234"), condition=Product.Condition.NEW)
        with self.assertRaises(ValidationError):
            product.full_clean()

    def test_seller_cannot_be_deleted_while_products_exist(self):
        seller = make_seller()
        make_product(seller)
        with self.assertRaises(ProtectedError):
            seller.delete()

    def test_description_length_is_limited(self):
        product = Product(
            seller=make_seller(),
            title="x",
            price=Decimal("1.00"),
            condition=Product.Condition.NEW,
            description="a" * 2001,
        )
        with self.assertRaises(ValidationError) as ctx:
            product.full_clean()
        self.assertIn("description", ctx.exception.message_dict)

    def test_description_stored_verbatim_for_template_escaping(self):
        # 存储层不做"清洗"，由模板自动转义负责渲染安全（SR-14）。
        payload = "<script>alert(1)</script>"
        product = make_product(make_seller(), description=payload)
        self.assertEqual(Product.objects.get(pk=product.pk).description, payload)

    def test_ordering_newest_first(self):
        seller = make_seller()
        older = make_product(seller, title="older")
        newer = make_product(seller, title="newer")
        newer.created_at = older.created_at + timedelta(seconds=1)
        newer.save(update_fields=["created_at"])
        self.assertEqual(list(Product.objects.values_list("title", flat=True)), ["newer", "older"])


class CreateSampleProductTests(TestCase):
    def run_command(self, **kwargs):
        out = StringIO()
        call_command("create_sample_product", stdout=out, **kwargs)
        return out.getvalue()

    def test_creates_product_for_existing_seller(self):
        make_seller("seller_a")
        output = self.run_command(seller="seller_a")
        product = Product.objects.get()
        self.assertEqual(product.seller.username, "seller_a")
        self.assertEqual(product.price, Decimal("30.00"))
        self.assertEqual(product.status, Product.Status.ON_SALE)
        self.assertEqual(product.condition, Product.Condition.LIKE_NEW)
        self.assertIn("已创建商品", output)

    def test_create_seller_flag_creates_regular_unusable_user(self):
        self.run_command(seller="seller_new", create_seller=True)
        user = User.objects.get(username="seller_new")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(Product.objects.count(), 1)

    def test_unknown_seller_without_flag_fails_and_creates_nothing(self):
        with self.assertRaises(CommandError):
            self.run_command(seller="ghost")
        self.assertEqual(Product.objects.count(), 0)
        self.assertFalse(User.objects.filter(username="ghost").exists())

    def test_invalid_prices_fail_and_create_nothing(self):
        make_seller("seller_a")
        for bad in ("abc", "0", "-5", "1.234"):
            with self.subTest(price=bad):
                with self.assertRaises(CommandError):
                    self.run_command(seller="seller_a", price=bad)
        self.assertEqual(Product.objects.count(), 0)

    def test_invalid_condition_fails(self):
        make_seller("seller_a")
        with self.assertRaises(CommandError):
            self.run_command(seller="seller_a", condition="not-a-choice")
        self.assertEqual(Product.objects.count(), 0)


class ProductListTests(TestCase):
    def setUp(self):
        self.seller = make_seller("seller_a")
        self.url = reverse("catalog:product-list")

    def test_lists_only_on_sale_products_newest_first(self):
        make_product(self.seller, title="older", price=Decimal("30.00"))
        make_product(self.seller, title="newer", price=Decimal("12.50"))
        make_product(self.seller, title="delisted-item", status=Product.Status.DELISTED)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "newer")
        self.assertContains(response, "older")
        self.assertNotContains(response, "delisted-item")
        self.assertLess(
            response.content.index(b"newer"), response.content.index(b"older")
        )

    def test_shows_price_with_two_decimals_seller_and_local_time(self):
        product = make_product(self.seller, price=Decimal("12.50"))

        response = self.client.get(self.url)

        self.assertContains(response, "12.50")
        self.assertContains(response, "seller_a")
        expected_time = timezone.localtime(product.created_at).strftime("%Y-%m-%d %H:%M")
        self.assertContains(response, expected_time)

    def test_empty_state_when_no_products(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "暂时没有在售商品")
        self.assertNotContains(response, "Traceback")

    def test_html_in_title_is_escaped(self):
        make_product(self.seller, title="<script>alert(1)</script>")

        response = self.client.get(self.url)

        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_invalid_page_parameter_returns_404_not_500(self):
        make_product(self.seller, title="only-item")
        self.assertEqual(self.client.get(self.url, {"page": 1}).status_code, 200)
        for bad in ("abc", "-1", "0", "999999"):
            with self.subTest(page=bad):
                response = self.client.get(self.url, {"page": bad})
                self.assertEqual(response.status_code, 404)

    def test_pagination_limits_page_size(self):
        for i in range(25):
            make_product(self.seller, title=f"item-{i:02d}")

        first = self.client.get(self.url)
        second = self.client.get(self.url, {"page": 2})

        self.assertEqual(len(first.context["products"]), 20)
        self.assertEqual(len(second.context["products"]), 5)
        self.assertContains(second, "item-04")  # 第 2 页按发布时间倒序包含最早的 5 件
        self.assertNotContains(second, "item-24")

    def test_seller_is_fetched_without_per_row_queries(self):
        for i in range(5):
            make_product(self.seller, title=f"item-{i}")

        # 只统计 SELECT：ATOMIC_REQUESTS 为每个请求额外发出 SAVEPOINT/RELEASE 语句，不属于业务查询。
        with CaptureQueriesContext(connection) as context:
            self.client.get(self.url)
        selects = [q["sql"] for q in context.captured_queries if q["sql"].lstrip().upper().startswith("SELECT")]
        self.assertEqual(len(selects), 2, selects)  # 1 次计数 + 1 次分页查询


class ProductCreateTests(TestCase):
    def setUp(self):
        self.user = make_seller("seller_a")
        self.url = reverse("catalog:product-create")
        self.valid = {
            "title": "机械键盘",
            "price": "30.00",
            "condition": Product.Condition.LIKE_NEW,
            "description": "几乎全新",
        }

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/login/?next={self.url}")

    def test_logged_in_get_renders_form_with_csrf_and_no_identity_fields(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        for field in ("title", "price", "description", "condition"):
            self.assertContains(response, f'name="{field}"')
        self.assertNotContains(response, 'name="seller"')
        self.assertNotContains(response, 'name="status"')

    def test_valid_post_creates_on_sale_product_for_current_user(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, self.valid)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("catalog:product-list"))
        product = Product.objects.get()
        self.assertEqual(product.seller, self.user)
        self.assertEqual(product.status, Product.Status.ON_SALE)
        self.assertEqual(product.price, Decimal("30.00"))
        self.assertContains(self.client.get(reverse("catalog:product-list")), "机械键盘")

    def test_request_body_cannot_set_seller_or_status(self):
        other = make_seller("seller_b")
        self.client.force_login(self.user)
        response = self.client.post(
            self.url, {**self.valid, "seller": other.pk, "status": Product.Status.DELISTED}
        )

        self.assertEqual(response.status_code, 302)
        product = Product.objects.get()
        self.assertEqual(product.seller, self.user)
        self.assertEqual(product.status, Product.Status.ON_SALE)

    def test_non_numeric_price_returns_form_error_not_500(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {**self.valid, "price": "abc"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "errorlist")
        self.assertEqual(Product.objects.count(), 0)

    def test_invalid_values_are_rejected_without_writing(self):
        self.client.force_login(self.user)
        cases = {
            "price-zero": {**self.valid, "price": "0"},
            "price-negative": {**self.valid, "price": "-5"},
            "price-three-decimals": {**self.valid, "price": "1.234"},
            "condition-invalid": {**self.valid, "condition": "not-a-choice"},
            "title-empty": {**self.valid, "title": ""},
            "title-too-long": {**self.valid, "title": "x" * 101},
            "description-too-long": {**self.valid, "description": "d" * 2001},
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "errorlist")
        self.assertEqual(Product.objects.count(), 0)

    def test_script_in_description_is_shown_as_text_on_list_page(self):
        self.client.force_login(self.user)
        payload = "<script>alert(1)</script>"
        response = self.client.post(self.url, {**self.valid, "description": payload})

        self.assertEqual(response.status_code, 302)
        listing = self.client.get(reverse("catalog:product-list"))
        self.assertNotContains(listing, payload)
        self.assertContains(listing, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_post_without_csrf_token_is_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(self.url, self.valid)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Product.objects.count(), 0)

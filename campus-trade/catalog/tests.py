from datetime import timedelta
from decimal import Decimal
import json
from io import StringIO
import re
import uuid

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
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
from orders.models import Order

User = get_user_model()

INLINE_SCRIPT = re.compile(rb"<script(?![^>]*\bsrc=)[^>]*>", re.I)
CSRF_META = re.compile(r'name="csrf-token" content="([^"]+)"')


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
            response.content.index(b">newer</a>"), response.content.index(b">older</a>")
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
        def select_statements(product_count):
            Product.objects.all().delete()
            for i in range(product_count):
                make_product(self.seller, title=f"item-{i}")
            # 只统计 SELECT：ATOMIC_REQUESTS 为每个请求额外发出 SAVEPOINT/RELEASE 语句，不属于业务查询。
            with CaptureQueriesContext(connection) as context:
                self.client.get(self.url)
            return [q["sql"] for q in context.captured_queries if q["sql"].lstrip().upper().startswith("SELECT")]

        few, many = select_statements(5), select_statements(15)

        self.assertEqual(len(few), len(many))  # 查询条数不随商品数量增长（无逐行查询）
        self.assertFalse(any('FROM "auth_user" WHERE' in sql for sql in many))  # 卖家随列表一次取出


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


class ProductDetailTests(TestCase):
    def setUp(self):
        self.seller = make_seller("seller_a")
        self.product = make_product(self.seller)
        self.url = reverse("catalog:product-detail", args=[self.product.pk])

    def test_shows_full_fields_and_escapes_description(self):
        self.product.description = "<script>alert(1)</script>"
        self.product.save(update_fields=["description"])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "30.00")
        self.assertContains(response, "几乎全新")
        self.assertContains(response, "seller_a")
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertIsNone(INLINE_SCRIPT.search(response.content))

    def test_anonymous_sees_login_link_instead_of_order_button(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="place-order"')
        self.assertContains(response, f'href="/login/?next={self.url}"')

    def test_logged_in_buyer_sees_order_button_and_script(self):
        buyer = make_seller("buyer_a")
        self.client.force_login(buyer)

        response = self.client.get(self.url)

        self.assertContains(response, f'id="place-order" data-product-id="{self.product.pk}"')
        self.assertContains(response, "csrf-token")
        self.assertContains(response, "catalog/js/order.js")
        self.assertIsNone(INLINE_SCRIPT.search(response.content))

    def test_seller_does_not_see_order_button_for_own_product(self):
        self.client.force_login(self.seller)

        response = self.client.get(self.url)

        self.assertNotContains(response, 'id="place-order"')
        self.assertContains(response, "这是您发布的商品")

    def test_delisted_product_has_no_order_button(self):
        self.product.status = Product.Status.DELISTED
        self.product.save(update_fields=["status"])
        self.client.force_login(make_seller("buyer_a"))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="place-order"')
        self.assertContains(response, "该商品已下架")

    def test_already_ordered_product_has_no_order_button(self):
        buyer = make_seller("buyer_a")
        Order.objects.create(product=self.product, buyer=buyer, seller=self.seller,
                             amount_snapshot=self.product.price)
        self.client.force_login(make_seller("buyer_b"))

        response = self.client.get(self.url)

        self.assertNotContains(response, 'id="place-order"')
        self.assertContains(response, "该商品已被下单")

    def test_missing_product_returns_404(self):
        self.assertEqual(self.client.get("/products/999999/").status_code, 404)

    def test_page_csrf_token_works_for_order_api_end_to_end(self):
        """页面脚本依赖的机制：meta 中的令牌可通过 X-CSRFToken 头提交 JSON 下单。"""
        buyer = make_seller("buyer_a")
        call_command("init_balance", "buyer_a", "100.00")
        client = Client(enforce_csrf_checks=True)
        client.force_login(buyer)
        page = client.get(self.url)
        token = CSRF_META.search(page.content.decode()).group(1)
        payload = json.dumps({"product_id": self.product.pk, "listing_version": page.context["listing_version"]})

        denied = client.post("/api/orders/", data=payload, content_type="application/json")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(Order.objects.count(), 0)

        created = client.post("/api/orders/", data=payload, content_type="application/json",
                              HTTP_X_CSRFTOKEN=token)
        self.assertEqual(created.status_code, 201)
        order_id = created.json()["id"]
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, Product.Status.DELISTED)

        self.assertEqual(client.get(f"/orders/{order_id}/").status_code, 200)


class OrderPageTests(TestCase):
    def setUp(self):
        self.order_id = uuid.uuid4()
        self.url = reverse("catalog:order-page", args=[self.order_id])

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/login/?next={self.url}")

    def test_logged_in_gets_shell_with_api_url_and_no_inline_script(self):
        self.client.force_login(make_seller("buyer_a"))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'data-api-url="/api/orders/{self.order_id}/"')
        self.assertContains(response, "catalog/js/order.js")
        self.assertIsNone(INLINE_SCRIPT.search(response.content))

    def test_order_script_is_available_as_static_file(self):
        self.assertIsNotNone(finders.find("catalog/js/order.js"))


class ProductSearchTests(TestCase):
    def setUp(self):
        self.seller = make_seller("seller_a")
        self.url = reverse("catalog:product-list")
        make_product(self.seller, title="Mechanical Keyboard", description="blue switches")
        make_product(self.seller, title="Classical Guitar", description="nylon strings")

    def search(self, query):
        return self.client.get(self.url, {"q": query})

    def listed_titles(self, response):
        return [product.title for product in response.context["products"]]

    def test_search_matches_title_and_description_case_insensitively(self):
        self.assertEqual(self.listed_titles(self.search("KEYBOARD")), ["Mechanical Keyboard"])
        self.assertEqual(self.listed_titles(self.search("nylon")), ["Classical Guitar"])

    def test_empty_or_whitespace_query_lists_everything(self):
        for query in ("", "   "):
            with self.subTest(query=query):
                response = self.search(query)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(self.listed_titles(response)), 2)

    def test_sql_injection_payloads_return_no_products_and_leave_data_intact(self):
        payloads = [
            "' OR 1=1 --",
            "' OR '1'='1",
            "'; DROP TABLE catalog_product; --",
            "\" OR \"\"=\"",
            "%' UNION SELECT NULL --",
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                response = self.search(payload)
                self.assertEqual(response.status_code, 200)  # 无 500
                self.assertEqual(self.listed_titles(response), [])  # 注入串没有扩大结果集
        self.assertEqual(Product.objects.count(), 2)  # 表与数据完好

    def test_like_wildcards_are_treated_as_literal_characters(self):
        make_product(self.seller, title="100% new cable")
        make_product(self.seller, title="under_score item")

        self.assertEqual(self.listed_titles(self.search("%")), ["100% new cable"])
        self.assertEqual(self.listed_titles(self.search("_")), ["under_score item"])

    def test_search_only_covers_on_sale_products(self):
        make_product(self.seller, title="Keyboard (delisted)", status=Product.Status.DELISTED)

        self.assertEqual(self.listed_titles(self.search("keyboard")), ["Mechanical Keyboard"])

    def test_search_results_are_escaped(self):
        make_product(self.seller, title="<script>alert(1)</script>")

        response = self.search("<script>")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_overlong_query_is_truncated_without_error(self):
        response = self.search("k" * 500)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["query"]), 100)

    def test_pagination_links_keep_the_search_query(self):
        for i in range(21):
            make_product(self.seller, title=f"Keyboard variant {i:02d}")
        first = self.search("variant")

        self.assertEqual(len(first.context["products"]), 20)
        self.assertContains(first, 'q=variant&page=2')
        second = self.client.get(self.url, {"q": "variant", "page": 2})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(second.context["products"]), 1)  # 21 件商品，第 2 页 1 件

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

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

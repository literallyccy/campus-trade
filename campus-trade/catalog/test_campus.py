"""校区分区（FR-11）与校区管理员辖区总览（FR-12）的测试。"""
import importlib
from decimal import Decimal

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Membership
from catalog.models import Product

User = get_user_model()
Role = Membership.Role
PASSWORD = "Correct-Pass-123"


def make_user(username, campus="", role=Role.MEMBER):
    user = User.objects.create_user(username=username, password=PASSWORD)
    if campus or role != Role.MEMBER:
        Membership.objects.create(user=user, role=role, campus=campus)
    return user


def make_product(seller, title, campus="", status=Product.Status.ON_SALE, description=""):
    return Product.objects.create(
        seller=seller, title=title, price=Decimal("30.00"),
        condition=Product.Condition.LIKE_NEW, campus=campus, status=status, description=description,
    )


class CampusAssignmentTests(TestCase):
    """FR-11：发布时校区由服务端按卖家所属校区写入。"""

    def setUp(self):
        self.url = reverse("catalog:product-create")
        self.valid = {"title": "机械键盘", "price": "30.00", "condition": "like_new", "description": ""}

    def publish(self, user, extra=None):
        self.client.force_login(user)
        return self.client.post(self.url, {**self.valid, **(extra or {})})

    def test_product_gets_sellers_campus_from_membership(self):
        seller = make_user("seller_a", campus="A")

        self.assertEqual(self.publish(seller).status_code, 302)
        self.assertEqual(Product.objects.get().campus, "A")

    def test_seller_without_campus_leaves_product_unassigned(self):
        seller = make_user("seller_none")

        self.assertEqual(self.publish(seller).status_code, 302)
        self.assertEqual(Product.objects.get().campus, "")

    def test_campus_in_request_is_ignored(self):
        seller = make_user("seller_a", campus="A")

        self.assertEqual(self.publish(seller, {"campus": "B"}).status_code, 302)
        self.assertEqual(Product.objects.get().campus, "A")

    def test_form_tells_seller_their_campus(self):
        self.client.force_login(make_user("seller_a", campus="A"))

        response = self.client.get(self.url)

        self.assertContains(response, "A")
        self.assertNotContains(response, 'name="campus"')


class CampusFilterTests(TestCase):
    """FR-11：列表按校区筛选，并与关键词、分类、翻页联动。"""

    def setUp(self):
        self.seller_a = make_user("seller_a", campus="A")
        self.seller_b = make_user("seller_b", campus="B")
        self.seller_none = make_user("seller_none")
        self.item_a = make_product(self.seller_a, "A 校区的键盘", campus="A", description="blue switches")
        self.item_b = make_product(self.seller_b, "B 校区的吉他", campus="B")
        self.item_none = make_product(self.seller_none, "未分区的台灯", campus="")
        self.url = reverse("catalog:product-list")

    def titles(self, response):
        return sorted(product.title for product in response.context["products"])

    def test_all_products_without_filter(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.titles(response), ["A 校区的键盘", "B 校区的吉他", "未分区的台灯"])

    def test_filter_shows_only_that_campus(self):
        response = self.client.get(self.url, {"campus": "A"})

        self.assertEqual(self.titles(response), ["A 校区的键盘"])
        self.assertContains(response, '<option value="A" selected>')

    def test_filter_combines_with_keyword(self):
        response = self.client.get(self.url, {"campus": "A", "q": "blue"})

        self.assertEqual(self.titles(response), ["A 校区的键盘"])
        self.assertEqual(self.titles(self.client.get(self.url, {"campus": "B", "q": "blue"})), [])

    def test_campus_options_come_from_memberships_only(self):
        make_product(self.seller_none, "伪造校区的商品", campus="X")

        response = self.client.get(self.url)

        self.assertEqual(list(response.context["campuses"]), ["A", "B"])
        self.assertNotContains(response, 'value="X"')

    def test_invalid_or_unknown_campus_does_not_error(self):
        for bad in ("x" * 33, "a\x00b", "unknown-campus"):
            with self.subTest(campus=bad):
                response = self.client.get(self.url, {"campus": bad})
                self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.client.get(self.url, {"campus": "x" * 33}).context["products"]), 3)

    def test_category_link_and_pager_keep_campus(self):
        for i in range(21):
            make_product(self.seller_a, f"A 校区商品 {i:02d}", campus="A")
        response = self.client.get(self.url, {"campus": "A"})

        self.assertContains(response, "campus=A&amp;category=")
        self.assertContains(response, "campus=A&amp;page=2")
        self.assertEqual(len(self.client.get(self.url, {"campus": "A", "page": 2}).context["products"]), 2)

    def test_list_and_detail_show_campus(self):
        listing = self.client.get(self.url)
        detail = self.client.get(reverse("catalog:product-detail", args=[self.item_none.pk]))

        self.assertContains(listing, "未分区")
        self.assertContains(detail, "未分区")
        self.assertContains(self.client.get(reverse("catalog:product-detail", args=[self.item_a.pk])), "A")


class CampusOverviewTests(TestCase):
    """FR-12：校区管理员的辖区商品总览（只读）。"""

    def setUp(self):
        self.admin = make_user("admin_a", campus="A", role=Role.ADMIN)
        make_user("admin_rootless", campus="", role=Role.ADMIN)
        self.url = reverse("catalog:campus-overview")
        self.live = make_product(make_user("seller_a", campus="A"), "在售", campus="A")
        self.withdrawn = make_product(make_user("seller_a2", campus="A"), "已撤回", campus="A", status=Product.Status.WITHDRAWN)
        make_product(make_user("seller_b", campus="B"), "外校区", campus="B")

    def test_anonymous_is_redirected_and_non_admins_get_403(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for user in (make_user("member", campus="A"), make_user("admin_rootless2", role=Role.ADMIN)):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_admin_sees_only_own_campus_with_counts(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual([p.title for p in response.context["products"]], ["已撤回", "在售"])
        self.assertNotContains(response, "外校区")
        self.assertEqual(response.context["total"], 2)
        self.assertEqual(response.context["counts"][Product.Status.ON_SALE], 1)
        self.assertEqual(response.context["counts"][Product.Status.WITHDRAWN], 1)

    def test_overview_is_read_only(self):
        self.client.force_login(self.admin)

        self.assertEqual(self.client.post(self.url, {"pk": self.live.pk}).status_code, 405)
        self.live.refresh_from_db()
        self.assertEqual(self.live.status, Product.Status.ON_SALE)


class CampusBackfillTests(TestCase):
    def test_backfill_uses_sellers_membership_campus(self):
        migration = importlib.import_module("catalog.migrations.0005_product_campus")
        seller = make_user("seller_a", campus="A")
        rootless = make_user("seller_none")
        assigned = make_product(seller, "应回填", campus="")
        untouched = make_product(rootless, "保持未分区", campus="")
        make_product(seller, "已是其他校区", campus="B")

        migration.backfill_campus(apps, None)

        assigned.refresh_from_db()
        untouched.refresh_from_db()
        self.assertEqual(assigned.campus, "A")
        self.assertEqual(untouched.campus, "")
        self.assertEqual(Product.objects.get(title="已是其他校区").campus, "B")

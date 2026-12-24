"""订单留言（FR-14）的测试：对象级权限、输入校验与转义。"""
import re
import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Membership
from notes.models import OrderNote
from orders.models import Order

User = get_user_model()
PASSWORD = "Correct-Pass-123"
INLINE_HTML = re.compile(rb"<script(?![^>]*\bsrc=)[^>]*>|<style[^>]*>|\sstyle=", re.I)


def make_user(username, role=None, campus=""):
    user = User.objects.create_user(username=username, password=PASSWORD)
    if role is not None:
        Membership.objects.create(user=user, role=role, campus=campus)
    return user


class OrderNoteTests(TestCase):
    def setUp(self):
        self.buyer = make_user("buyer_a")
        self.seller = make_user("seller_a")
        self.outsider = make_user("buyer_b")
        self.order = Order.objects.create(
            buyer=self.buyer, seller=self.seller, amount_snapshot=Decimal("30.00")
        )
        self.url = reverse("notes:order-notes", args=[self.order.pk])

    def post_note(self, user, body, client=None):
        client = client or self.client
        client.force_login(user)
        return client.post(self.url, {"body": body})

    def bodies(self, response):
        return [note.body for note in response.context["notes"]]

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/login/?next={self.url}")

    def test_participants_can_view_but_outsiders_and_staff_roles_cannot(self):
        for user in (self.buyer, self.seller):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 200)
        auditor = make_user("auditor", Membership.Role.AUDITOR, "A")
        arbiter = make_user("arbiter", Membership.Role.ARBITRATOR, "A")
        for user in (self.outsider, auditor, arbiter):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 403)
                self.assertEqual(self.post_note(user, "你好").status_code, 403)

    def test_hidden_and_missing_orders_have_identical_responses(self):
        self.client.force_login(self.outsider)
        missing = reverse("notes:order-notes", args=[uuid.uuid4()])
        for method in ("get", "post"):
            with self.subTest(method=method):
                request = getattr(self.client, method)
                hidden = request(self.url, {"body": "你好"})
                absent = request(missing, {"body": "你好"})
                self.assertEqual(hidden.status_code, 403)
                self.assertEqual(absent.status_code, 403)
                self.assertEqual(hidden.content, absent.content)

    def test_participant_posts_and_both_parties_see_it(self):
        response = self.post_note(self.buyer, "今天下午三点图书馆门口见")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.url)
        note = OrderNote.objects.get()
        self.assertEqual(note.order, self.order)
        self.assertEqual(note.author, self.buyer)
        self.assertEqual(self.bodies(self.client.get(self.url)), ["今天下午三点图书馆门口见"])
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(self.url), "buyer_a")

    def test_notes_are_listed_in_chronological_order(self):
        first = OrderNote.objects.create(order=self.order, author=self.buyer, body="第一条")
        later = OrderNote.objects.create(order=self.order, author=self.seller, body="第二条")
        later.created_at = first.created_at + timedelta(seconds=1)
        later.save(update_fields=["created_at"])
        self.client.force_login(self.buyer)

        self.assertEqual(self.bodies(self.client.get(self.url)), ["第一条", "第二条"])

    def test_notes_are_scoped_to_their_order(self):
        other = Order.objects.create(buyer=self.buyer, seller=self.seller, amount_snapshot=Decimal("5.00"))
        OrderNote.objects.create(order=other, author=self.buyer, body="别的订单的留言")
        self.client.force_login(self.buyer)

        self.assertEqual(self.bodies(self.client.get(self.url)), [])

    def test_invalid_bodies_are_rejected_without_writing(self):
        cases = {
            "empty": "",
            "whitespace": "   \n  ",
            "too-long": "x" * 1001,
            "null-byte": "你好\x00",
            "escape-char": "你好\x1b[31m",
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                response = self.post_note(self.buyer, body)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(OrderNote.objects.count(), 0)

    def test_newlines_are_preserved_and_markup_is_escaped(self):
        self.post_note(self.buyer, "第一行\n<script>alert(1)</script>")

        page = self.client.get(self.url)

        self.assertNotContains(page, "<script>alert(1)</script>")
        self.assertContains(page, "第一行<br")  # 换行由 linebreaks 转为 <br>
        self.assertContains(page, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertIsNone(INLINE_HTML.search(page.content))

    def test_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.buyer)

        self.assertEqual(client.post(self.url, {"body": "你好"}).status_code, 403)
        self.assertEqual(OrderNote.objects.count(), 0)

    def test_notes_cannot_be_edited_or_deleted_through_this_page(self):
        self.client.force_login(self.buyer)

        self.assertEqual(self.client.put(self.url).status_code, 405)
        self.assertEqual(self.client.delete(self.url).status_code, 405)
        self.assertEqual(self.client.patch(self.url).status_code, 405)

    def test_order_page_links_to_notes(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("catalog:order-page", args=[self.order.pk]))

        self.assertContains(response, self.url)

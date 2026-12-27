"""期末业务约束回归。仅使用 Django TestCase 创建的临时数据。"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils.html import escape

from accounts.access import Role, assign
from accounts.models import Account, LedgerEntry, Membership
from catalog.models import Product
from core.models import AuditEvent
from orders.models import OrderStatus
from orders.services.order_flow import IllegalTransition, NotParticipant
from orders.services.ordering import create_order
from orders.services.settlement import settle


class DeliveryChecks(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.buyer, self.seller, self.reader = [
            users.create_user(name) for name in ('student', 'vendor', 'reader')
        ]
        Membership.objects.create(user=self.reader, role=Role.AUDITOR)
        self.member = Membership.objects.create(user=self.buyer, role=Role.MEMBER)
        Account.objects.create(user=self.buyer, available=100, total=100)
        Account.objects.create(user=self.seller)
        self.item = Product.objects.create(
            seller=self.seller, price=33, title="O'Reilly 手册",
            description="A & B 两册，重量 < 1 kg", condition='like_new',
        )

    def snapshot(self, order):
        order.refresh_from_db()
        funds = list(Account.objects.order_by('pk').values_list('available', 'frozen', 'total'))
        return order.status, funds, LedgerEntry.objects.count(), AuditEvent.objects.count()

    def test_01_buyer_scope(self):
        order = create_order(buyer=self.buyer, product_id=self.item.pk)
        before = self.snapshot(order)
        with self.assertRaises(NotParticipant):
            settle(order.pk, self.seller)
        self.assertEqual(self.snapshot(order), before)

    def test_02_audit_role_is_read_only(self):
        count = AuditEvent.objects.filter(action='role.change').count()
        with self.assertRaises(PermissionError):
            assign(self.reader, self.buyer.pk, Role.AUDITOR, '')
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, Role.MEMBER)
        self.assertEqual(AuditEvent.objects.filter(action='role.change').count(), count)

    def test_03_literal_title_search_preserves_records(self):
        Product.objects.create(seller=self.seller, price=8, title='笔记本', condition='like_new')
        def records():
            return list(Product.objects.order_by('pk').values())
        before = records()
        response = self.client.get(reverse('catalog:product-list'), {'q': "O'Reilly"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([x.pk for x in response.context['products']], [self.item.pk])
        self.assertEqual(records(), before)

    def test_04_plain_text_round_trip(self):
        response = self.client.get(reverse('catalog:product-detail', args=[self.item.pk]))
        self.assertContains(response, escape(self.item.description))
        self.assertNotContains(response, self.item.description)
        self.assertEqual(Product.objects.get(pk=self.item.pk).description, self.item.description)

    def test_05_pending_order_keeps_frozen_balance(self):
        order = create_order(buyer=self.buyer, product_id=self.item.pk)
        before = self.snapshot(order)
        self.assertEqual(before[0], OrderStatus.PENDING_PAYMENT)
        self.assertEqual(before[1], [(67, 33, 100), (0, 0, 0)])
        with self.assertRaises(IllegalTransition):
            settle(order.pk, self.buyer)
        self.assertEqual(self.snapshot(order), before)

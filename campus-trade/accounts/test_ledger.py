from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, InvariantViolation, LedgerEntry, Membership
from catalog.models import Product
from core.models import AuditEvent
from orders.models import Order, OrderStatus, Vote
from orders.services import disputes, gateway
from orders.services.expiry import cancel_pending, expire_order
from orders.services.order_flow import IllegalTransition, ship
from orders.services.ordering import create_order
from orders.services.settlement import settle, auto_confirm


@override_settings(ENABLE_DEMO_GATEWAY=True, IS_PRODUCTION=False,
                   PAYMENT_GATEWAY_SECRET='ledger-test-only')
class LedgerTests(TestCase):
    def setUp(self):
        self.buyer, self.seller, self.other = [
            get_user_model().objects.create_user(name) for name in ('buyer', 'seller', 'other')
        ]
        Account.objects.create(user=self.buyer, available=100, total=100)
        self.product = Product.objects.create(
            seller=self.seller, title='耳机', condition='like_new', price=Decimal('30.00'))
        self.url = reverse('accounts:ledger')

    def order(self):
        return create_order(buyer=self.buyer, product_id=self.product.pk)

    def shipped(self):
        order = self.order()
        gateway.demo_pay(order.pk, self.buyer)
        ship(order.pk, self.seller, 'SF-123')
        return order

    def assert_ledger(self, user, *expected):
        rows = LedgerEntry.objects.filter(owner_id=user.pk).order_by('pk')
        self.assertEqual(list(rows.values_list(
            'kind', 'available_delta', 'frozen_delta', 'total_delta',
            'available_after', 'frozen_after', 'total_after')), list(expected))

    def test_settle_records_two_sides_once_and_no_movement_on_payment_or_shipment(self):
        order = self.shipped()
        self.assert_ledger(self.buyer, ('opening', 0, 0, 0, 100, 0, 100),
                           ('freeze', -30, 30, 0, 70, 30, 100))
        self.assert_ledger(self.seller)
        settle(order.pk, self.buyer)
        with self.assertRaises(IllegalTransition):
            settle(order.pk, self.buyer)
        self.assert_ledger(self.buyer, ('opening', 0, 0, 0, 100, 0, 100),
                           ('freeze', -30, 30, 0, 70, 30, 100),
                           ('payment', 0, -30, -30, 70, 0, 70))
        self.assert_ledger(self.seller, ('income', 30, 0, 30, 30, 0, 30))
        event = AuditEvent.objects.get(action='order.confirm')
        self.assertEqual(LedgerEntry.objects.filter(event=event, reference=order.pk).count(), 2)

    def test_cancel_then_expire_new_order_does_not_change_total(self):
        cancel_pending(self.order().pk, self.buyer)
        order = self.order()
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(hours=2))
        self.assertTrue(expire_order(order.pk))
        self.assertFalse(expire_order(order.pk))
        self.assert_ledger(self.buyer, ('opening', 0, 0, 0, 100, 0, 100),
                           ('freeze', -30, 30, 0, 70, 30, 100),
                           ('cancel', 30, -30, 0, 100, 0, 100),
                           ('freeze', -30, 30, 0, 70, 30, 100),
                           ('expire', 30, -30, 0, 100, 0, 100))
        self.assert_ledger(self.seller)

    def test_auto_confirmation_releases_once(self):
        order = self.shipped()
        Order.objects.filter(pk=order.pk).update(shipped_at=timezone.now() - timedelta(days=8))
        self.assertTrue(auto_confirm(order.pk))
        self.assertFalse(auto_confirm(order.pk))
        self.assert_ledger(self.seller, ('income', 30, 0, 30, 30, 0, 30))
        self.assertEqual(LedgerEntry.objects.filter(event__action='order.auto_confirm').count(), 2)

    def arbitrate(self, decision):
        order = self.shipped()
        case = disputes.open_dispute(order.pk, self.buyer, '商品有损伤')
        for name in ('reviewer1', 'reviewer2'):
            reviewer = get_user_model().objects.create_user(name)
            Membership.objects.create(user=reviewer, role=Membership.Role.ARBITRATOR)
            disputes.vote(order.pk, reviewer, decision, case.review_round, '已核对订单记录和双方说明')
            self.assert_ledger(reviewer)

    def test_dispute_refund_unfreezes_only(self):
        self.arbitrate(Vote.Decision.REFUND)
        self.assert_ledger(self.buyer, ('opening', 0, 0, 0, 100, 0, 100),
                           ('freeze', -30, 30, 0, 70, 30, 100),
                           ('refund', 30, -30, 0, 100, 0, 100))
        self.assert_ledger(self.seller)

    def test_dispute_release_pays_seller(self):
        self.arbitrate(Vote.Decision.RELEASE)
        self.assert_ledger(self.seller, ('income', 30, 0, 30, 30, 0, 30))
        self.assertEqual(LedgerEntry.objects.filter(event__action='dispute.release').count(), 2)

    def test_topup_duplicate_delivery_records_only_once(self):
        row, _ = gateway.request_topup(self.other, str(uuid4()), '0.01')
        self.assert_ledger(self.other)
        payload = gateway._demo_payload({'kind': 'topup', 'topup_id': str(row.pk), 'amount': '0.01'})
        self.assertEqual(gateway.credit(**payload)['status'], 'processed')
        self.assertEqual(gateway.credit(**payload)['status'], 'duplicate')
        penny = Decimal('0.01')
        self.assert_ledger(self.other, ('topup', penny, 0, penny, penny, 0, penny))
        self.assertEqual(LedgerEntry.objects.get().reference, row.pk)

    def test_topup_write_failure_leaves_credit_retryable(self):
        row, _ = gateway.request_topup(self.other, str(uuid4()), '5.00')
        with patch.object(LedgerEntry.objects, 'create', side_effect=RuntimeError('unavailable')):
            with self.assertRaises(RuntimeError):
                gateway.demo_credit(row.pk, self.other)
        row.refresh_from_db()
        self.assertIsNone(row.credited_at)
        self.assertFalse(Account.objects.filter(user=self.other, total__gt=0).exists())
        self.assertFalse(AuditEvent.objects.filter(action='topup.credit').exists())
        self.assert_ledger(self.other)
        gateway.demo_credit(row.pk, self.other)
        self.assert_ledger(self.other, ('topup', 5, 0, 5, 5, 0, 5))

    def test_write_failure_rolls_back_both_sides_order_and_audit(self):
        order = self.shipped()
        create = LedgerEntry.objects.create

        def write(**kwargs):
            if kwargs['kind'] == 'income':
                raise RuntimeError('seller entry unavailable')
            return create(**kwargs)

        with patch.object(LedgerEntry.objects, 'create', side_effect=write):
            with self.assertRaises(RuntimeError):
                settle(order.pk, self.buyer)
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.SHIPPED)
        self.assertEqual(Account.objects.get(user=self.buyer).frozen, 30)
        self.assertFalse(Account.objects.filter(user=self.seller, total__gt=0).exists())
        self.assertFalse(AuditEvent.objects.filter(action='order.confirm').exists())
        self.assertFalse(LedgerEntry.objects.filter(kind__in=['income', 'payment']).exists())

    def test_append_only_and_continuity(self):
        order = self.order()
        for change in (lambda: LedgerEntry.objects.update(kind='income'),
                       lambda: LedgerEntry.objects.all().delete()):
            with self.assertRaises(IntegrityError), transaction.atomic():
                change()
        # 账本外改钱后阻断下一笔，不能悄悄引入一个新的期初余额。
        Account.objects.filter(user=self.buyer).update(total=101, available=71)
        with self.assertRaises(InvariantViolation):
            cancel_pending(order.pk, self.buyer)
        self.assertEqual(LedgerEntry.objects.count(), 2)

    def test_only_owner_can_browse_search_and_follow_reference(self):
        order = self.order()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url).status_code, 405)
        result = self.client.get(self.url, {'reference': str(order.pk), 'owner_id': self.buyer.pk})
        self.assertContains(result, '没有匹配的流水')
        self.assertNotContains(result, 'class="ledger-entry"')
        self.client.force_login(self.buyer)
        result = self.client.get(self.url, {'reference': str(order.pk), 'kind': 'freeze'})
        self.assertContains(result, 'class="ledger-entry"', count=1)
        self.assertContains(result, reverse('catalog:order-page', args=[order.pk]))
        self.assertContains(result, '+30.00')
        self.assertIn('no-store', result['Cache-Control'])
        invalid = self.client.get(self.url, {'reference': 'invalid'})
        self.assertContains(invalid, '请填写完整的订单号或充值单号')
        self.assertNotContains(invalid, 'class="ledger-entry"')

    def test_local_reset_tracks_adjustments_and_pagination_keeps_filter(self):
        for amount in range(1, 14):
            call_command('init_balance', self.buyer.username, str(amount), stdout=StringIO())
        self.assertEqual(LedgerEntry.objects.filter(kind='reset').order_by('id').first().total_delta, -99)
        self.client.force_login(self.buyer)
        result = self.client.get(self.url, {'kind': 'reset'})
        self.assertContains(result, 'class="ledger-entry"', count=12)
        self.assertContains(result, '?kind=reset&amp;page=2')
        result = self.client.get(self.url, {'kind': 'reset', 'page': 2})
        self.assertContains(result, 'class="ledger-entry"', count=1)
        self.assertContains(result, '-99.00')

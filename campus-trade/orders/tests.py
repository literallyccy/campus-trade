"""A 部分的核心逻辑测试。

覆盖四块：
    PaymentCallbackTests  验签（A2）与幂等（A3）
    OrderFlowTests        状态机（A4）
    SettlementTests       确认收货与结算（A5）
    OrderDetailTests      订单详情的对象级权限（SR-03）
"""
import json
import time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import Account
from orders.models import Order, OrderStatus, PaymentCallback
from orders.services.order_flow import IllegalTransition, can_transition, transition
from orders.services.payment import (
    AmountMismatch,
    IllegalOrderState,
    NonceConflict,
    SignatureInvalid,
    TimestampExpired,
    compute_signature,
    handle_callback,
)
from orders.services.settlement import NotParticipant, settle

User = get_user_model()


# ---------------------------------------------------------------------------
# 验签与幂等
# ---------------------------------------------------------------------------
class PaymentCallbackTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user('buyer', password='x')
        self.seller = User.objects.create_user('seller', password='x')
        self.buyer_acc = Account.objects.create(user=self.buyer)
        self.seller_acc = Account.objects.create(user=self.seller)

        # 买家初始 100，下单 30 后：可用 70、冻结 30、总额 100
        self.buyer_acc.deposit(Decimal('100.00'))
        self.buyer_acc.freeze(Decimal('30.00'))
        self.buyer_acc.save()

        self.order = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            amount_snapshot=Decimal('30.00'),
            status=OrderStatus.PENDING_PAYMENT,
        )

    def _build(self, *, amount='30.00', nonce='nonce-1', timestamp=None):
        body = json.dumps({'order_id': str(self.order.id), 'amount': amount})
        ts = str(int(time.time()) if timestamp is None else timestamp)
        signature = compute_signature(body, ts, nonce)
        return {'body': body, 'timestamp': ts, 'nonce': nonce, 'signature': signature}

    def _assert_money_untouched(self):
        self.buyer_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.available, Decimal('70.00'))
        self.assertEqual(self.buyer_acc.frozen, Decimal('30.00'))
        self.assertEqual(self.buyer_acc.total, Decimal('100.00'))

    def test_valid_callback_marks_paid_without_touching_money(self):
        result = handle_callback(**self._build())

        self.assertEqual(result['status'], 'processed')
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PAID)
        # 回调只改状态，钱仍冻在原处
        self._assert_money_untouched()

    def test_bad_signature_rejected(self):
        payload = self._build()
        payload['signature'] = '0' * 64

        with self.assertRaises(SignatureInvalid):
            handle_callback(**payload)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PENDING_PAYMENT)
        self._assert_money_untouched()
        self.assertEqual(PaymentCallback.objects.count(), 0)

    def test_expired_timestamp_rejected(self):
        payload = self._build(timestamp=int(time.time()) - 3600)

        with self.assertRaises(TimestampExpired):
            handle_callback(**payload)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PENDING_PAYMENT)

    def test_amount_mismatch_rejected(self):
        payload = self._build(amount='1.00')

        with self.assertRaises(AmountMismatch):
            handle_callback(**payload)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PENDING_PAYMENT)

    def test_replay_same_nonce_processed_once(self):
        payload = self._build()

        first = handle_callback(**payload)
        second = handle_callback(**payload)
        third = handle_callback(**payload)

        self.assertEqual(first['status'], 'processed')
        self.assertEqual(second['status'], 'duplicate')
        self.assertEqual(third['status'], 'duplicate')
        self.assertEqual(PaymentCallback.objects.count(), 1)
        self._assert_money_untouched()

    def test_same_nonce_on_other_order_is_rejected(self):
        """幂等键跨订单复用是冲突，不是重复投递。"""
        other = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            amount_snapshot=Decimal('30.00'),
            status=OrderStatus.PENDING_PAYMENT,
        )
        handle_callback(**self._build(nonce='shared-nonce'))

        body = json.dumps({'order_id': str(other.id), 'amount': '30.00'})
        ts = str(int(time.time()))
        with self.assertRaises(NonceConflict):
            handle_callback(
                body=body, timestamp=ts, nonce='shared-nonce',
                signature=compute_signature(body, ts, 'shared-nonce'),
            )

        other.refresh_from_db()
        self.assertEqual(other.status, OrderStatus.PENDING_PAYMENT)
        self.assertEqual(PaymentCallback.objects.count(), 1)

    def test_first_valid_callback_on_illegal_state_is_rejected_and_rolled_back(self):
        """新 nonce 首次到达，但订单已不在待支付：拒绝，且连回调记录一起回滚。"""
        Order.objects.filter(pk=self.order.pk).update(status=OrderStatus.CANCELLED)

        with self.assertRaises(IllegalOrderState):
            handle_callback(**self._build(nonce='brand-new-nonce'))

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.CANCELLED)
        # 关键：这条无效回调不能被记下来，否则它会占住 nonce，
        # 网关换个 nonce 重试反而又能打进来。
        self.assertEqual(PaymentCallback.objects.filter(idempotency_key='brand-new-nonce').count(), 0)

    def test_http_nonce_conflict_returns_409(self):
        other = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            amount_snapshot=Decimal('30.00'),
            status=OrderStatus.PENDING_PAYMENT,
        )
        handle_callback(**self._build(nonce='http-nonce'))

        body = json.dumps({'order_id': str(other.id), 'amount': '30.00'})
        ts = str(int(time.time()))
        resp = self.client.post(
            '/api/orders/payment/callback/',
            data=body,
            content_type='application/json',
            HTTP_X_TIMESTAMP=ts,
            HTTP_X_NONCE='http-nonce',
            HTTP_X_SIGNATURE=compute_signature(body, ts, 'http-nonce'),
        )
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['error'], 'nonce_conflict')

    def test_http_illegal_state_returns_409(self):
        Order.objects.filter(pk=self.order.pk).update(status=OrderStatus.CANCELLED)
        payload = self._build(nonce='http-new-nonce')

        resp = self.client.post(
            '/api/orders/payment/callback/',
            data=payload['body'],
            content_type='application/json',
            HTTP_X_TIMESTAMP=payload['timestamp'],
            HTTP_X_NONCE=payload['nonce'],
            HTTP_X_SIGNATURE=payload['signature'],
        )
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()['error'], 'illegal_order_state')


# ---------------------------------------------------------------------------
# 状态机
# ---------------------------------------------------------------------------
class OrderFlowTests(TestCase):
    def setUp(self):
        buyer = User.objects.create_user('buyer2', password='x')
        seller = User.objects.create_user('seller2', password='x')
        self.order = Order.objects.create(
            buyer=buyer,
            seller=seller,
            amount_snapshot=Decimal('30.00'),
            status=OrderStatus.PENDING_PAYMENT,
        )

    def test_legal_transition_succeeds(self):
        transition(self.order.id, OrderStatus.PAID)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PAID)

    def test_skipping_steps_rejected(self):
        with self.assertRaises(IllegalTransition):
            transition(self.order.id, OrderStatus.COMPLETED)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PENDING_PAYMENT)

    def test_terminal_state_has_no_exit(self):
        Order.objects.filter(pk=self.order.pk).update(status=OrderStatus.COMPLETED)
        for target in (OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.REFUNDED):
            self.assertFalse(can_transition(OrderStatus.COMPLETED, target))
        with self.assertRaises(IllegalTransition):
            transition(self.order.id, OrderStatus.REFUNDED)


# ---------------------------------------------------------------------------
# 确认收货与结算
# ---------------------------------------------------------------------------
class SettlementTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user('buyer3', password='x')
        self.seller = User.objects.create_user('seller3', password='x')
        self.buyer_acc = Account.objects.create(user=self.buyer)
        self.seller_acc = Account.objects.create(user=self.seller)

        self.buyer_acc.deposit(Decimal('100.00'))
        self.buyer_acc.freeze(Decimal('30.00'))
        self.buyer_acc.save()

        self.order = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            amount_snapshot=Decimal('30.00'),
            status=OrderStatus.SHIPPED,
        )

    def test_settle_moves_frozen_money_to_seller(self):
        settle(self.order.id, self.buyer)

        self.buyer_acc.refresh_from_db()
        self.seller_acc.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(self.order.status, OrderStatus.COMPLETED)
        self.assertEqual(self.buyer_acc.available, Decimal('70.00'))
        self.assertEqual(self.buyer_acc.frozen, Decimal('0.00'))
        self.assertEqual(self.buyer_acc.total, Decimal('70.00'))
        self.assertEqual(self.seller_acc.available, Decimal('30.00'))
        self.assertEqual(self.seller_acc.total, Decimal('30.00'))

    def test_non_buyer_cannot_settle(self):
        with self.assertRaises(NotParticipant):
            settle(self.order.id, self.seller)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.SHIPPED)

    def test_wrong_status_rejected(self):
        Order.objects.filter(pk=self.order.pk).update(status=OrderStatus.PAID)
        with self.assertRaises(Exception):
            settle(self.order.id, self.buyer)

        self.buyer_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.frozen, Decimal('30.00'))

    def test_settle_twice_only_releases_once(self):
        settle(self.order.id, self.buyer)
        with self.assertRaises(Exception):
            settle(self.order.id, self.buyer)

        self.buyer_acc.refresh_from_db()
        self.seller_acc.refresh_from_db()
        self.assertEqual(self.buyer_acc.frozen, Decimal('0.00'))
        self.assertEqual(self.seller_acc.available, Decimal('30.00'))


# ---------------------------------------------------------------------------
# 订单详情：对象级权限
# ---------------------------------------------------------------------------
class OrderDetailTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user('buyer4', password='x')
        self.seller = User.objects.create_user('seller4', password='x')
        self.outsider = User.objects.create_user('outsider', password='x')
        for user in (self.buyer, self.seller, self.outsider):
            Account.objects.create(user=user)

        self.order = Order.objects.create(
            buyer=self.buyer,
            seller=self.seller,
            amount_snapshot=Decimal('30.00'),
            status=OrderStatus.PAID,
        )
        self.url = f'/api/orders/{self.order.id}/'

    def test_buyer_can_read(self):
        self.client.force_login(self.buyer)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['id'], str(self.order.id))

    def test_seller_can_read(self):
        self.client.force_login(self.seller)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)

    def test_outsider_gets_403_without_fields(self):
        self.client.force_login(self.outsider)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 403)
        body = resp.json()
        self.assertNotIn('amount', body)
        self.assertNotIn('status', body)

    def test_anonymous_gets_401(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 401)

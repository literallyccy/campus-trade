import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.access import Role
from accounts.models import Account, Membership
from catalog.models import Product
from core.models import AuditEvent
from orders.models import Dispute, Order, OrderStatus, TopUp, Vote
from orders.services import disputes, gateway
from orders.services.expiry import expire_order
from orders.services.order_flow import IllegalTransition, ship
from orders.services.ordering import create_order
from orders.services.payment import compute_signature, IllegalOrderState
from orders.services.settlement import auto_confirm, settle

User = get_user_model()
BASE = '/api/orders/'


def signed(data, nonce='payment-test'):
    body = json.dumps(data)
    ts = str(int(time.time()))
    return dict(body=body, timestamp=ts, nonce=nonce, signature=compute_signature(body, ts, nonce))


class Market:
    def setUp(self):
        self.buyer, self.seller, self.other, self.j1, self.j2 = [
            User.objects.create_user(name) for name in ('alice', 'bob', 'outsider', 'judge1', 'judge2')]
        for judge in (self.j1, self.j2):
            Membership.objects.create(user=judge, role=Role.ARBITRATOR)
        Account.objects.create(user=self.buyer, available=100, total=100)
        self.product = Product.objects.create(title='球拍', seller=self.seller, price=60,
                                              condition='like_new')
        self.order = create_order(buyer=self.buyer, product_id=self.product.pk)
        self.url = BASE + str(self.order.pk) + '/'

    def shipped(self):
        gateway.demo_pay(self.order.pk, self.buyer)
        ship(self.order.pk, self.seller, 'SF1024')

    def check_money(self, available, frozen, seller):
        buyer = Account.objects.get(user=self.buyer)
        self.assertEqual((buyer.available, buyer.frozen, buyer.total),
                         (available, frozen, available + frozen))
        other = Account.objects.filter(user=self.seller).first()
        self.assertEqual((other.total, other.available) if other else (0, 0), (seller, seller))


@override_settings(ENABLE_DEMO_GATEWAY=True, PAYMENT_GATEWAY_SECRET='local-automated-test')
class CoreFlows(Market, TestCase):
    def test_new_users_publish_pay_ship_receipt(self):
        def register(name):
            secret = 'Example-only-649853'
            self.assertEqual(self.client.post('/register/', {
                'username': name, 'password1': secret, 'password2': secret,
            }).status_code, 201)
            self.assertEqual(self.client.post('/login/', {'username': name, 'password': secret}).status_code, 302)
            return User.objects.get(username=name)

        seller = register('seller2')
        result = self.client.post('/products/new/', {
            'title': '入门球拍', 'condition': 'like_new', 'price': '60.00', 'category': 'sport'})
        self.assertEqual(result.status_code, 302)
        pk = Product.objects.get(seller=seller).pk
        self.client.post('/logout/')
        buyer = register('buyer2')
        top = self.client.post(BASE+'topups/', {'amount': '100', 'request_id': str(uuid4())})
        self.assertEqual(top.status_code, 201)
        credit_url = BASE+'topups/'+top.json()['id']+'/demo-credit/'
        self.assertEqual(self.client.post(credit_url).status_code, 200)
        version = self.client.get(f'/products/{pk}/').context['listing_version']
        r = self.client.post(BASE, {'product_id': pk, 'amount': '1', 'listing_version': version},
                             content_type='application/json')
        self.assertEqual((r.status_code, r.json()['amount']), (201, '60.00'))
        url = BASE+r.json()['id']+'/'
        self.assertEqual(self.client.post(url+'demo-pay/').status_code, 200)
        self.assertEqual(self.client.post(url+'demo-pay/').status_code, 409)
        self.assertEqual(self.client.get('/api/me/').json()['frozen'], '60.00')
        self.client.force_login(seller)
        self.assertEqual(self.client.post(url+'ship/').status_code, 400)
        self.assertEqual(self.client.post(url+'ship/', {'tracking_number': 'SF100'}).status_code, 200)
        self.assertEqual(self.client.post(url+'confirm/').status_code, 403)
        self.client.force_login(buyer)
        self.assertEqual(self.client.get(url).json()['tracking_number'], 'SF100')
        result = self.client.post(url+'confirm/')
        self.assertEqual(result.status_code, 200)
        self.assertNotIn('seller_available', result.json())
        self.assertEqual(self.client.post(url+'confirm/').status_code, 409)
        self.assertEqual(Account.objects.get(user=seller).total, 60)
        self.assertEqual(Account.objects.get(user=buyer).total, 40)
        actions = AuditEvent.objects.filter(target='order:'+r.json()['id']).order_by('id')
        self.assertEqual(list(actions.values_list('action', flat=True)),
                         ['order.create', 'order.paid', 'order.ship', 'order.confirm'])

    def test_uniform_denial(self):
        self.client.force_login(self.other)
        for suffix in ['', 'ship/', 'confirm/', 'demo-pay/', 'dispute/']:
            for url in [self.url, BASE+str(uuid4())+'/']:
                r = self.client.post(url+suffix) if suffix else self.client.get(url)
                self.assertEqual((r.status_code, r.json()), (403, {'error': 'forbidden'}))

    @override_settings(IS_PRODUCTION=True)
    def test_no_production_simulation(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(self.url+'demo-pay/').status_code, 403)
        row, _ = gateway.request_topup(self.buyer, str(uuid4()), '15.00')
        self.assertEqual(self.client.post(BASE+f'topups/{row.pk}/demo-credit/').status_code, 403)
        self.check_money(40, 60, 0)

    def test_malformed_and_retried_recharge(self):
        self.client.force_login(self.buyer)
        path = BASE+'topups/'
        key = str(uuid4())
        for value in ['0', '-1', 'NaN', '2e3', '9.999', '100000000']:
            self.assertEqual(self.client.post(path, {'amount': value, 'request_id': key}).status_code, 400)
        for code in (201, 200):
            r = self.client.post(path, {'amount': '5.00', 'request_id': key})
            self.assertEqual(r.status_code, code)
        self.assertEqual(self.client.post(path, {'amount': '6', 'request_id': key}).status_code, 409)
        row = TopUp.objects.get()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(path+str(row.pk)+'/').status_code, 403)
        self.assertEqual(self.client.post(path+str(row.pk)+'/demo-credit/').status_code, 403)
        def notify(amount, nonce='topup-test', invalid=False):
            payload = signed({'kind': 'topup', 'amount': amount, 'topup_id': str(row.pk)}, nonce)
            return self.client.post(path+'callback/', payload['body'], content_type='application/json',
                                    headers={'X-Timestamp': payload['timestamp'], 'X-Nonce': nonce,
                                             'X-Signature': 'invalid' if invalid else payload['signature']})
        self.assertEqual(notify('6.00').status_code, 400)
        self.assertEqual(notify('5.00', invalid=True).status_code, 400)
        self.check_money(40, 60, 0)
        for expected in ('processed', 'duplicate'):
            self.assertEqual(notify('5.00').json()['status'], expected)
        self.assertEqual(notify('5.00', 'new-nonce').status_code, 409)
        self.check_money(45, 60, 0)

    def test_dispute_release_api(self):
        self.shipped()
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(self.url+'dispute/', {'reason': '需核实'}).status_code, 201)
        self.assertEqual(self.client.post(self.url+'confirm/').status_code, 409)
        data = {'decision': 'release', 'review_round': 1, 'reason': '符合交付条件'}
        def cast():
            return self.client.post(self.url+'vote/', data, content_type='application/json')
        self.assertEqual(cast().status_code, 403)
        self.client.force_login(self.j1)
        self.assertEqual(self.client.get(BASE+'disputes/').json()['cases'][0]['votes'], 0)
        self.assertEqual(cast().status_code, 200)
        self.assertEqual(cast().status_code, 409)
        self.check_money(40, 60, 0)
        self.client.force_login(self.j2)
        self.assertEqual(cast().json()['status'], 'resolved')
        self.assertEqual(cast().status_code, 409)
        self.check_money(40, 0, 60)

    def test_no_judging_own_case(self):
        self.shipped()
        Membership.objects.create(user=self.buyer, role=Role.ARBITRATOR)
        disputes.open_dispute(self.order.pk, self.seller, '核实')
        self.client.force_login(self.buyer)
        self.assertFalse(self.client.get(BASE+'disputes/').json()['cases'])
        self.assertEqual(self.client.post(self.url+'vote/', {'decision': 'refund', 'review_round': 1, 'reason': '商品破损'},
                                          content_type='application/json').status_code, 403)

    def test_disagreement_requires_fresh_review(self):
        self.shipped()
        case = disputes.open_dispute(self.order.pk, self.buyer, '运输损坏')
        disputes.vote(self.order.pk, self.j1, 'refund', 1, '实物破损')
        disputes.vote(self.order.pk, self.j2, 'release', 1, '商品符合约定')
        case.refresh_from_db()
        self.assertEqual(case.status, 'manual')
        self.check_money(40, 60, 0)
        admin = User.objects.create_superuser('supervisor', password=None)
        disputes.reopen(self.order.pk, admin)
        with self.assertRaises(IllegalTransition):
            disputes.vote(self.order.pk, self.j1, 'refund', 1, '实物破损')
        for judge in (self.j1, self.j2):
            disputes.vote(self.order.pk, judge, 'refund', 2, '实物破损')
        self.check_money(100, 0, 0)
        self.assertEqual(Vote.objects.count(), 4)
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, Product.Status.DELISTED)

    def test_expired_dispute_never_credits(self):
        self.shipped()
        case = disputes.open_dispute(self.order.pk, self.buyer, '核实')
        disputes.vote(self.order.pk, self.j1, 'release', 1, '商品符合约定')
        Dispute.objects.filter(pk=case.pk).update(deadline=timezone.now())
        self.client.force_login(self.j2)
        r = self.client.post(self.url+'vote/', {'decision': 'release', 'review_round': 1, 'reason': '符合交付条件'},
                             content_type='application/json')
        self.assertEqual(r.status_code, 409)
        case.refresh_from_db()
        self.assertEqual(case.status, 'manual')
        self.check_money(40, 60, 0)

    def test_timer_boundaries_and_dispute(self):
        self.shipped()
        def sweep():
            call_command('expire_orders', stdout=StringIO())
        Order.objects.filter(pk=self.order.pk).update(shipped_at=None)
        sweep()
        self.check_money(40, 60, 0)
        Order.objects.filter(pk=self.order.pk).update(shipped_at=timezone.now()-timedelta(days=6))
        sweep()
        self.check_money(40, 60, 0)
        Order.objects.filter(pk=self.order.pk).update(shipped_at=timezone.now()-timedelta(days=7))
        sweep()
        sweep()
        self.check_money(40, 0, 60)

    def test_scheduled_escalation(self):
        self.shipped()
        case = disputes.open_dispute(self.order.pk, self.buyer, '运输破损')
        Dispute.objects.filter(pk=case.pk).update(deadline=timezone.now())
        Order.objects.filter(pk=self.order.pk).update(shipped_at=timezone.now()-timedelta(days=8))
        call_command('expire_orders', stdout=StringIO())
        case.refresh_from_db()
        self.assertEqual(case.status, 'manual')
        self.check_money(40, 60, 0)

    def test_receipt_audit_failure_rolls_back(self):
        self.shipped()
        with patch('core.audit.record', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            settle(self.order.pk, self.buyer)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'shipped')
        self.check_money(40, 60, 0)


@override_settings(ENABLE_DEMO_GATEWAY=True, PAYMENT_GATEWAY_SECRET='local-automated-test')
class ConcurrentFlows(Market, TransactionTestCase):
    def race(self, *jobs):
        start = Barrier(len(jobs))

        def worker(job):
            try:
                start.wait(timeout=10)
                return job()
            except (IllegalTransition, IllegalOrderState):
                return None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            return list(pool.map(worker, jobs))

    def test_manual_and_scheduler_one_credit(self):
        self.shipped()
        Order.objects.filter(pk=self.order.pk).update(shipped_at=timezone.now()-timedelta(days=8))
        self.race(lambda: settle(self.order.pk, self.buyer), lambda: auto_confirm(self.order.pk))
        self.check_money(40, 0, 60)
        self.assertEqual(AuditEvent.objects.filter(action__in=['order.confirm', 'order.auto_confirm']).count(), 1)

    def test_dispute_and_confirm(self):
        self.shipped()
        self.race(lambda: disputes.open_dispute(self.order.pk, self.buyer, '破损'),
                  lambda: settle(self.order.pk, self.buyer))
        self.order.refresh_from_db()
        if self.order.status == OrderStatus.DISPUTED:
            self.check_money(40, 60, 0)
            self.assertEqual(Dispute.objects.count(), 1)
        else:
            self.assertEqual(self.order.status, OrderStatus.COMPLETED)
            self.check_money(40, 0, 60)
            self.assertEqual(Dispute.objects.count(), 0)

    def test_two_judges_and_duplicate_vote(self):
        self.shipped()
        disputes.open_dispute(self.order.pk, self.buyer, '破损')
        self.race(lambda: disputes.vote(self.order.pk, self.j1, 'refund', 1, '实物破损'),
                  lambda: disputes.vote(self.order.pk, self.j1, 'refund', 1, '实物破损'),
                  lambda: disputes.vote(self.order.pk, self.j2, 'refund', 1, '实物破损'))
        self.assertEqual(Vote.objects.count(), 2)
        self.assertEqual(AuditEvent.objects.filter(action='dispute.refund').count(), 1)
        self.check_money(100, 0, 0)

    def test_late_payment_and_expiry(self):
        Order.objects.filter(pk=self.order.pk).update(created_at=timezone.now()-timedelta(minutes=15))
        self.race(lambda: gateway.demo_pay(self.order.pk, self.buyer),
                  lambda: expire_order(self.order.pk))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.CANCELLED)
        self.check_money(100, 0, 0)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_on_sale)

    def test_concurrent_credit(self):
        row, _ = gateway.request_topup(self.buyer, str(uuid4()), '25')
        data = signed({'kind': 'topup', 'topup_id': str(row.pk), 'amount': '25.00'})
        results = self.race(*[lambda: gateway.credit(**data) for _ in range(8)])
        self.assertEqual(sum(r['status']=='processed' for r in results), 1)
        self.check_money(65, 60, 0)


@override_settings(ENABLE_DEMO_GATEWAY=True, PAYMENT_GATEWAY_SECRET='test-only-callback')
class AdditionalChecks(Market, TestCase):
    def test_denial_for_invalid_order_and_actions(self):
        self.client.force_login(self.other)
        expected = self.client.get(self.url)
        for result in (self.client.get(BASE+'not-an-order/'),
                       self.client.post(self.url+'cancel/'),
                       self.client.post(BASE+str(uuid4())+'/cancel/')):
            self.assertEqual((result.status_code, result.json()), (403, expected.json()))

    def test_buyer_cancellation_unfreezes_once_and_permits_new_order(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(self.url+'cancel/').json()['status'], 'cancelled')
        self.assertEqual(self.client.post(self.url+'cancel/').status_code, 409)
        self.assertEqual(self.client.post(self.url+'demo-pay/').status_code, 409)
        self.assertFalse(expire_order(self.order.pk))
        self.check_money(100, 0, 0)
        new = create_order(buyer=self.buyer, product_id=self.product.pk)
        self.assertNotEqual(new.pk, self.order.pk)
        self.check_money(40, 60, 0)

    def test_paid_cancel_rejected_and_no_release_on_revoked_first_vote(self):
        gateway.demo_pay(self.order.pk, self.buyer)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(self.url+'cancel/').status_code, 409)
        dispute = disputes.open_dispute(self.order.pk, self.buyer, '未发货')
        disputes.vote(self.order.pk, self.j1, 'release', 1, '商品符合约定')
        Membership.objects.filter(user=self.j1).update(role=Role.MEMBER)
        disputes.vote(self.order.pk, self.j2, 'release', 1, '商品符合约定')
        dispute.refresh_from_db()
        self.assertEqual(dispute.status, 'manual')
        self.check_money(40, 60, 0)

    def test_recharge_replay_cannot_affect_second_account(self):
        first, _ = gateway.request_topup(self.buyer, str(uuid4()), '15.00')
        second, _ = gateway.request_topup(self.seller, str(uuid4()), '15.00')
        for row, code in ((first, 200), (second, 409)):
            data = signed({'kind': 'topup', 'amount': '15.00', 'topup_id': str(row.pk)})
            result = self.client.post(BASE+'topups/callback/', data['body'], content_type='application/json',
                                      headers={'X-Timestamp': data['timestamp'], 'X-Nonce': data['nonce'],
                                               'X-Signature': data['signature']})
            self.assertEqual(result.status_code, code)
        self.check_money(55, 60, 0)
        second.refresh_from_db()
        self.assertIsNone(second.credited_at)

    def test_real_csrf_and_session_bound_payment(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.buyer)
        self.assertEqual(client.post(self.url+'demo-pay/').status_code, 403)
        client.get(f'/products/{self.product.pk}/')
        client.get('/products/new/')
        response = client.post(self.url+'demo-pay/', HTTP_X_CSRFTOKEN=client.cookies[settings.CSRF_COOKIE_NAME].value)
        self.assertEqual(response.status_code, 200)

    def test_rate_limit_without_additional_order(self):
        self.client.force_login(self.buyer)
        for _ in range(10):
            self.assertEqual(self.client.post(BASE, {'product_id': self.product.pk},
                                              content_type='application/json').status_code, 409)
        response = self.client.post(BASE, {'product_id': self.product.pk}, content_type='application/json')
        self.assertEqual(response.status_code, 429)
        self.assertTrue(0 < int(response['Retry-After']) <= 60)
        self.assertEqual(Order.objects.count(), 1)
        self.check_money(40, 60, 0)

    def test_no_expiry_before_deadline_and_reset_guard(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            call_command('init_balance', self.buyer.username, '100')
        Order.objects.filter(pk=self.order.pk).update(created_at=timezone.now()-timedelta(minutes=14))
        self.assertFalse(expire_order(self.order.pk))
        self.check_money(40, 60, 0)
        Order.objects.filter(pk=self.order.pk).update(created_at=timezone.now()-timedelta(minutes=16))
        call_command('expire_orders', stdout=StringIO())
        call_command('expire_orders', stdout=StringIO())
        self.check_money(100, 0, 0)
        self.assertEqual(AuditEvent.objects.filter(action='order.expire').count(), 1)

    def test_no_partial_refund_if_audit_fails(self):
        self.shipped()
        disputes.open_dispute(self.order.pk, self.seller, '退款')
        disputes.vote(self.order.pk, self.j1, 'refund', 1, '实物破损')
        with patch('core.audit.order_event', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            disputes.vote(self.order.pk, self.j2, 'refund', 1, '实物破损')
        self.check_money(40, 60, 0)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.DISPUTED)
        self.assertEqual(Vote.objects.count(), 1)
        disputes.vote(self.order.pk, self.j2, 'refund', 1, '实物破损')
        self.check_money(100, 0, 0)

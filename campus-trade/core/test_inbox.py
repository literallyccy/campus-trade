from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import Account, LedgerEntry, Membership
from catalog.models import Product
from core.models import AuditEvent, Notification
from orders.models import Order, OrderSnapshot, Vote
from orders.services import disputes, gateway
from orders.services.expiry import cancel_pending
from orders.services.ordering import create_order
from orders.services.payment import handle_callback


@override_settings(IS_PRODUCTION=False, ENABLE_DEMO_GATEWAY=True,
                   PAYMENT_GATEWAY_SECRET='inbox-test-only')
class InboxTests(TestCase):
    def setUp(self):
        self.buyer, self.seller, self.other = [
            get_user_model().objects.create_user(name) for name in ('buyer', 'seller', 'other')
        ]
        Account.objects.create(user=self.buyer, available=100, total=100)
        self.item = Product.objects.create(
            seller=self.seller, title='台灯', price=Decimal('30.00'), condition='like_new')

    def place(self):
        return create_order(buyer=self.buyer, product_id=self.item.pk)

    def test_one_receipt_per_party_and_scope(self):
        order = self.place()
        self.assertEqual(Notification.objects.count(), 2)
        message = self.buyer.inbox.get()
        self.assertIn('30.00', message.detail)
        self.assertNotIn('已冻结', self.seller.inbox.get().detail)
        self.assertEqual(self.client.get('/inbox/unread/').status_code, 401)
        self.assertEqual(self.client.get('/inbox/').status_code, 302)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get('/inbox/'), '订单已创建')
        self.assertEqual(self.client.get('/inbox/unread/').json(), {'unread': 0})
        link = reverse('inbox:open', args=[message.pk])
        self.assertEqual(self.client.post(link).status_code, 404)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(link).status_code, 405)
        self.assertContains(self.client.get('/inbox/?unread=1'), '订单已创建')
        self.assertEqual(self.client.get('/inbox/unread/').json()['unread'], 1)
        self.assertRedirects(self.client.post(link), f'/orders/{order.pk}/')
        self.assertNotContains(self.client.get('/inbox/?unread=1'), '订单已创建')
        self.assertEqual(self.client.get('/inbox/unread/').json()['unread'], 0)
        self.assertIsNone(self.seller.inbox.get().read_at)

    def test_bulk_read_preserves_new_arrivals_and_other_users(self):
        order = self.place()
        self.client.force_login(self.buyer)
        cutoff = self.client.get('/inbox/').context['latest']
        cancel_pending(order.pk, self.buyer)
        self.assertEqual(self.client.post('/inbox/read-all/', {'through': 'bad'}).status_code, 404)
        self.assertRedirects(self.client.post('/inbox/read-all/', {'through': cutoff}), '/inbox/')
        self.assertEqual(self.buyer.inbox.get(read_at=None).event.action, 'order.cancel')
        self.assertEqual(self.seller.inbox.filter(read_at=None).count(), 2)

    def test_read_actions_require_csrf(self):
        self.place()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.buyer)
        pk = self.buyer.inbox.get().pk
        self.assertEqual(client.post(f'/inbox/{pk}/open/').status_code, 403)
        self.assertEqual(client.post('/inbox/read-all/', {'through': pk}).status_code, 403)
        self.assertIsNone(self.buyer.inbox.get().read_at)

    def test_rollback_on_notification_failure_includes_snapshot_ledger_and_balance(self):
        with patch.object(Notification.objects, 'bulk_create', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.place()
        for model in (Order, OrderSnapshot, Notification, AuditEvent, LedgerEntry):
            self.assertFalse(model.objects.exists())
        account = Account.objects.get(user=self.buyer)
        self.assertEqual((account.available, account.frozen), (100, 0))
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, Product.Status.ON_SALE)

    def test_notes_go_to_counterparty_only_with_no_text_in_preview(self):
        order = self.place()
        url = f'/orders/{order.pk}/notes/'
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(url, {'body': '私密留言正文'}).status_code, 302)
        self.assertFalse(self.buyer.inbox.filter(group='note').exists())
        self.client.force_login(self.seller)
        page = self.client.get('/inbox/?group=note')
        self.assertContains(page, '新订单留言')
        self.assertNotContains(page, '私密留言正文')
        self.assertNotContains(page, '订单已创建')
        pk = self.seller.inbox.get(group='note').pk
        self.assertRedirects(self.client.post(f'/inbox/{pk}/open/'), url)

    def test_repeat_topup_callback_has_one_notification_and_link(self):
        row, _ = gateway.request_topup(self.buyer, str(uuid4()), '5.25')
        payload = gateway._demo_payload({'kind': 'topup', 'topup_id': str(row.pk), 'amount': '5.25'})
        for _ in range(2):
            gateway.credit(**payload)
        message = Notification.objects.get()
        self.assertEqual(message.recipient_id, self.buyer.pk)
        self.assertIn('5.25', message.detail)
        self.client.force_login(self.buyer)
        self.assertRedirects(self.client.post(f'/inbox/{message.pk}/open/'), reverse('accounts:ledger'))

    def test_repeated_payment_and_case_decision_do_not_expose_individual_votes(self):
        order = self.place()
        payload = gateway._demo_payload({'order_id': str(order.pk), 'amount': '30.00'})
        for _ in range(2):
            handle_callback(**payload)
        self.assertEqual(Notification.objects.filter(event__action='order.paid').count(), 2)
        case = disputes.open_dispute(order.pk, self.buyer, '和描述不符')
        disputes.submit_evidence(order.pk, self.buyer, case.review_round, '材料原文')
        message = Notification.objects.get(event__action='dispute.evidence')
        self.assertEqual(message.recipient_id, self.seller.pk)
        self.assertNotIn('材料原文', message.detail)
        for i in (1, 2):
            judge = get_user_model().objects.create_user(f'judge{i}')
            Membership.objects.create(user=judge, role=Membership.Role.ARBITRATOR)
            disputes.vote(order.pk, judge, Vote.Decision.REFUND, case.review_round, '意见原文', 1)
            self.assertFalse(Notification.objects.filter(event__action='dispute.vote').exists())
            self.assertEqual(Notification.objects.filter(event__action='dispute.refund').count(), 2 if i == 2 else 0)
        result = self.buyer.inbox.get(event__action='dispute.refund')
        self.assertNotIn('意见原文', result.detail)
        self.client.force_login(self.buyer)
        self.assertRedirects(self.client.post(f'/inbox/{result.pk}/open/'), f'/evidence/{order.pk}/')

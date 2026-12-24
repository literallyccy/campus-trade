from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.access import Role
from accounts.models import Account, Membership
from core.models import AuditEvent
from orders.models import Dispute, Order, OrderStatus, Vote
from orders.services.disputes import open_dispute

User = get_user_model()


class StaffPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.buyer, cls.seller, cls.first, cls.second, cls.reader = [
            User.objects.create_user(name) for name in ('buyer', 'seller', 'j1', 'j2', 'reader')]
        cls.supervisor = User.objects.create_superuser('supervisor')
        for judge in (cls.first, cls.second):
            Membership.objects.create(user=judge, role=Role.ARBITRATOR)
        Membership.objects.create(user=cls.reader, role=Role.AUDITOR)
        Account.objects.create(user=cls.buyer, total=50, available=10, frozen=40)
        cls.order = Order.objects.create(buyer=cls.buyer, seller=cls.seller,
                                         amount_snapshot=40, status=OrderStatus.PAID)
        cls.case = open_dispute(cls.order.pk, cls.buyer, '<b>货物有损坏</b>')
        cls.queue = reverse('staff:disputes')
        cls.detail = reverse('staff:case', args=[cls.order.pk])
        cls.audit = reverse('staff:audit')

    def vote(self, judge, decision='refund', number=1):
        self.client.force_login(judge)
        return self.client.post(self.detail, {
            'operation': 'vote', 'review_round': number, 'decision': decision, 'confirm': 'on',
            'reason': '根据提交的订单资料核对', 'evidence_count': 0,
        })

    def test_roles_and_parties(self):
        self.assertEqual(self.client.get(self.queue).status_code, 302)
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(self.queue).status_code, 403)
        self.assertEqual(self.client.get(self.audit).status_code, 403)
        Membership.objects.create(user=self.seller, role=Role.ARBITRATOR)
        self.assertNotContains(self.client.get(self.queue), self.detail)
        self.assertEqual(self.vote(self.seller).status_code, 403)
        for path in (self.detail, reverse('staff:case', args=[uuid4()])):
            self.assertEqual(self.client.get(path).status_code, 403)
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(self.queue).status_code, 403)
        self.assertEqual(self.client.post(self.audit).status_code, 403)
        self.assertFalse(Vote.objects.exists())

    def test_review_form_requires_csrf_and_explicit_confirmation(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.first)
        data = {'operation': 'vote', 'review_round': 1, 'decision': 'release',
                'reason': '符合交付条件', 'evidence_count': 0}
        self.assertEqual(client.post(self.detail, {**data, 'confirm': 'on'}).status_code, 403)
        self.client.force_login(self.first)
        self.assertContains(self.client.post(self.detail, data), 'id_confirm')
        self.assertFalse(Vote.objects.exists())

    def test_queue_and_two_independent_refund_votes(self):
        self.client.force_login(self.first)
        self.assertContains(self.client.get(self.queue), self.detail)
        detail = self.client.get(self.detail)
        self.assertContains(detail, '&lt;b&gt;货物有损坏&lt;/b&gt;')
        self.assertIn('no-store', detail['Cache-Control'])
        self.assertRedirects(self.vote(self.first), self.queue)
        self.assertNotContains(self.client.get(self.detail), 'id_decision')
        self.vote(self.first)
        self.assertEqual(Vote.objects.count(), 1)
        self.assertEqual(Account.objects.get(user=self.buyer).frozen, 40)
        self.assertRedirects(self.vote(self.second), self.queue)
        self.assertEqual(Account.objects.get(user=self.buyer).available, 50)
        self.assertEqual(Order.objects.get().status, OrderStatus.REFUNDED)
        self.assertNotContains(self.client.get(self.queue), self.detail)
        self.assertEqual(self.client.get(self.detail).status_code, 403)

    def test_manual_reopen_preserves_history_and_rejects_old_round(self):
        self.vote(self.first, 'release')
        self.vote(self.second, 'refund')
        self.assertEqual(Dispute.objects.get().status, Dispute.Status.MANUAL)
        self.client.force_login(self.supervisor)
        self.assertContains(self.client.get(self.queue), self.detail)
        self.assertContains(self.client.get(self.detail), '重新开启复核')
        reopen = {'operation': 'reopen', 'review_round': 1, 'confirm': 'on'}
        self.assertRedirects(self.client.post(self.detail, reopen), self.queue)
        self.vote(self.first, number=1)
        self.assertEqual(Vote.objects.count(), 2)
        self.assertContains(self.client.get(self.detail), '0 / 2')
        self.vote(self.first, 'release', number=2)
        self.vote(self.second, 'release', number=2)
        self.assertEqual(Vote.objects.count(), 4)
        self.assertEqual(Account.objects.get(user=self.seller).available, 40)
        self.assertEqual(Order.objects.get().status, OrderStatus.COMPLETED)

    def test_expired_vote_escalates_without_moving_funds(self):
        Dispute.objects.update(deadline=timezone.now() - timedelta(minutes=1))
        self.client.force_login(self.first)
        self.assertNotContains(self.client.get(self.detail), 'submit-review')
        self.vote(self.first)
        self.assertEqual(Dispute.objects.get().status, Dispute.Status.MANUAL)
        self.assertEqual(Account.objects.get(user=self.buyer).frozen, 40)
        self.assertFalse(Vote.objects.exists())

    def test_audit_matches_raw_uuid_and_preserves_filters(self):
        self.client.force_login(self.reader)
        params = {'target': str(self.order.pk), 'action': 'dispute.open', 'actor_id': self.buyer.pk}
        result = self.client.get(self.audit, params)
        self.assertContains(result, 'order:' + str(self.order.pk))
        self.assertEqual(result.context['page'].paginator.count, 1)
        self.assertEqual(self.client.get(self.audit, {'actor_id': -1}).context['page'].paginator.count, 0)
        AuditEvent.objects.bulk_create([
            AuditEvent(action='fixture', source='system', target='product:1') for _ in range(26)
        ])
        self.assertContains(self.client.get(self.audit, {'action': 'fixture'}), 'action=fixture&amp;page=2')
        self.assertEqual(len(self.client.get(self.audit, {'action': 'fixture', 'page': 2}).context['page']), 1)

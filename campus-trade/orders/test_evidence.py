"""争议证据、独立复核及裁决可见性。所有场景均使用测试库中的独立订单。"""
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.access import Role
from accounts.models import Account, Membership
from core.models import AuditEvent, Notification

from .models import Dispute, Evidence, Order, OrderSnapshot, OrderStatus, Vote
from .services import disputes


def picture():
    raw = BytesIO()
    Image.new('RGB', (25, 40), 'white').save(raw, format='PNG')
    return SimpleUploadedFile('私人照片.png', raw.getvalue(), content_type='image/png')


class EvidenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.buyer, cls.seller, cls.first, cls.second, cls.reader, cls.other = [
            user.objects.create_user(name)
            for name in ('buyer', 'seller', 'first', 'second', 'reader', 'other')
        ]
        cls.supervisor = user.objects.create_superuser('supervisor')
        for judge in (cls.first, cls.second):
            Membership.objects.create(user=judge, role=Role.ARBITRATOR)
        Membership.objects.create(user=cls.reader, role=Role.AUDITOR)
        Account.objects.create(user=cls.buyer, total=50, available=10, frozen=40)
        cls.order = Order.objects.create(
            buyer=cls.buyer, seller=cls.seller, amount_snapshot=40, status=OrderStatus.SHIPPED,
            tracking_number='SHIP2001', shipped_at=timezone.now(),
        )
        OrderSnapshot.objects.create(order=cls.order, title='下单时的耳机', description='右耳完好',
                                     condition='九成新', category='音频')
        cls.case = disputes.open_dispute(cls.order.pk, cls.buyer, '实物与描述不符')
        cls.page = reverse('evidence:case', args=[cls.order.pk])
        cls.staff = reverse('staff:case', args=[cls.order.pk])
        cls.vote = reverse('orders:vote', args=[cls.order.pk])

    def submit(self, user, body='右耳无声', number=1, **extra):
        self.client.force_login(user)
        return self.client.post(self.page, {'review_round': number, 'body': body, **extra})

    def cast(self, user, **extra):
        self.client.force_login(user)
        return self.client.post(self.vote, {
            'review_round': 1, 'decision': 'refund', **extra,
        }, content_type='application/json')

    def test_private_evidence_and_authorization(self):
        self.assertRedirects(self.submit(self.buyer, '<b>测试</b>', photo=picture(),
                                         author=self.other.pk), self.page)
        row = Evidence.objects.get()
        self.assertEqual(row.author, self.buyer)
        event = AuditEvent.objects.get(action='dispute.evidence')
        self.assertEqual(event.actor_id, self.buyer.pk)
        self.assertEqual(event.after, f'evidence:{row.pk}')
        self.assertEqual(Notification.objects.get(event=event).recipient, self.seller)
        self.assertNotIn('测试', Notification.objects.get(event=event).detail)
        image_url = reverse('evidence:image', args=[self.order.pk, row.pk])
        self.assertEqual(Client().get(image_url).status_code, 302)
        for user in (self.other, self.reader, self.supervisor):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.page).status_code, 403)
            self.assertEqual(self.client.get(image_url).status_code, 403)
        self.assertEqual(self.submit(self.other).status_code, 403)
        self.assertEqual(Evidence.objects.count(), 1)
        self.assertRedirects(self.submit(self.seller, '发货时正常'), self.page)
        for user in (self.seller, self.buyer, self.first):
            self.client.force_login(user)
            response = self.client.get(self.staff if user == self.first else self.page)
            self.assertContains(response, '&lt;b&gt;测试&lt;/b&gt;')
            self.assertContains(response, '发货时正常')
            self.assertContains(response, image_url)
            self.assertNotContains(response, '私人照片.png')
            self.assertIn('no-store', response['Cache-Control'])
            photo = self.client.get(image_url)
            self.assertEqual(photo['Content-Type'], 'image/jpeg')
            self.assertIn('no-store', photo['Cache-Control'])
            self.assertEqual(Image.open(BytesIO(photo.content)).format, 'JPEG')
            wrong = reverse('evidence:image', args=[uuid4(), row.pk])
            self.assertEqual(self.client.get(wrong).status_code, 403)
        self.assertContains(response, '下单时的耳机')
        self.assertContains(response, 'SHIP2001')
        self.assertEqual(self.client.get(self.page).status_code, 403)

    def test_csrf_bad_input_and_expiry(self):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.buyer)
        self.assertEqual(strict.post(self.page, {'body': '说明', 'review_round': 1}).status_code, 403)
        for body in ('  ', '字' * 1001, '\u200b'):
            self.assertEqual(self.submit(self.buyer, body).status_code, 400)
        for photo in (SimpleUploadedFile('a.jpg', b'invalid'), [picture(), picture()]):
            self.assertEqual(self.submit(self.buyer, photo=photo).status_code, 400)
        self.assertEqual(self.submit(self.buyer, number=2).status_code, 409)
        Dispute.objects.update(deadline=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.submit(self.seller).status_code, 409)
        self.assertFalse(Evidence.objects.exists())

    def test_limits_are_per_party_per_round(self):
        for i in range(disputes.MAX_EVIDENCE_PER_PARTY):
            disputes.submit_evidence(self.order.pk, self.seller, 1, f'发货凭证 {i}')
        self.assertEqual(self.submit(self.seller).status_code, 409)
        self.assertContains(self.client.get(self.page), '本轮举证已达上限')
        self.assertRedirects(self.submit(self.buyer), self.page)
        self.assertEqual(Evidence.objects.count(), disputes.MAX_EVIDENCE_PER_PARTY + 1)

    def test_independent_votes_bind_to_materials_and_reasons(self):
        self.assertEqual(self.cast(self.first).status_code, 400)
        for reason in ('', '字' * 501, '\u200b', 42):
            self.assertEqual(self.cast(self.first, reason=reason).status_code, 400)
        form = {'operation': 'vote', 'decision': 'refund', 'confirm': 'on',
                'review_round': 1, 'evidence_count': 0}
        self.assertContains(self.client.post(self.staff, form), 'id_reason')
        self.submit(self.buyer, photo=picture())
        image_url = reverse('evidence:image', args=[self.order.pk, Evidence.objects.get().pk])
        self.assertEqual(self.cast(self.first, reason='材料新增').status_code, 409)
        self.client.post(self.staff, {**form, 'reason': '旧表单'})
        self.assertFalse(Vote.objects.exists())
        queue = self.client.get(reverse('orders:queue')).json()['cases'][0]
        self.assertEqual(queue['evidence_count'], 1)
        self.assertEqual(self.cast(self.first, reason='实物有损伤', evidence_count=1).status_code, 200)
        self.assertEqual(self.submit(self.seller).status_code, 409)
        self.assertNotContains(self.client.get(self.page), '实物有损伤')
        self.client.force_login(self.second)
        self.assertNotContains(self.client.get(self.staff), '实物有损伤')
        self.assertNotContains(self.client.get(reverse('orders:queue')), '实物有损伤')
        self.assertRedirects(self.client.post(self.staff, {
            **form, 'reason': '有<明显>破损', 'evidence_count': 1,
        }), reverse('staff:disputes'))
        self.assertEqual(self.client.get(image_url).status_code, 403)
        for user in (self.buyer, self.seller):
            self.client.force_login(user)
            result = self.client.get(self.page)
            self.assertContains(result, '实物有损伤')
            self.assertContains(result, '有&lt;明显&gt;破损')
            self.assertContains(result, '已退款给买家')
            self.assertNotContains(result, 'submit-evidence')
            self.assertEqual(self.client.get(image_url).status_code, 200)

    def test_reopened_round_retains_evidence_but_hides_old_votes(self):
        self.submit(self.buyer, photo=picture())
        image_url = reverse('evidence:image', args=[self.order.pk, Evidence.objects.get().pk])
        self.cast(self.first, reason='首轮意见一', evidence_count=1)
        self.cast(self.second, reason='首轮意见二', evidence_count=1, decision='release')
        self.assertEqual(self.client.get(image_url).status_code, 403)
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(image_url).status_code, 200)
        self.assertNotContains(self.client.get(self.staff), '首轮意见一')
        disputes.reopen(self.order.pk, self.supervisor)
        self.assertEqual(self.client.get(image_url).status_code, 403)
        self.assertEqual(self.submit(self.seller).status_code, 409)
        self.assertRedirects(self.submit(self.seller, '签收单', number=2), self.page)
        for user in (self.first, self.second):
            result = self.cast(user, decision='release', reason='符合约定', review_round=2,
                               evidence_count=2)
            self.assertEqual(result.status_code, 200)
        self.client.force_login(self.buyer)
        result = self.client.get(self.page)
        self.assertContains(result, '右耳无声')
        self.assertContains(result, '签收单')
        self.assertContains(result, '已放款给卖家')
        self.assertContains(result, '符合约定', count=2)
        self.assertNotContains(result, '首轮意见')

    def test_saved_evidence_and_reasons_are_append_only(self):
        from django.db import IntegrityError, transaction

        self.submit(self.buyer, '提交时的说明')
        self.assertEqual(self.cast(self.first, reason='原始意见', evidence_count=1).status_code, 200)
        for mutation in (
            lambda: Evidence.objects.update(body='修改'),
            lambda: Evidence.objects.all().delete(),
            lambda: Vote.objects.update(reason='修改'),
            lambda: Vote.objects.all().delete(),
            lambda: Vote.objects.create(dispute=self.case, arbitrator=self.second, review_round=1,
                                        decision='release', reason='  '),
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                mutation()
        self.assertEqual(Evidence.objects.get().body, '提交时的说明')
        self.assertEqual(Vote.objects.get().reason, '原始意见')

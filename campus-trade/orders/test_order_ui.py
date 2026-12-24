"""订单页面与同源 JSON 接口的衔接，不代替状态机与并发测试。"""
import json
import re
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, Membership
from catalog.models import Product
from orders.models import Order, OrderStatus
from orders.services.expiry import PAYMENT_WINDOW
from orders.services.ordering import create_order

User = get_user_model()


@override_settings(IS_PRODUCTION=False, ENABLE_DEMO_GATEWAY=True,
                   PAYMENT_GATEWAY_SECRET='unit-test-only')
class OrderPageActionsTests(TestCase):
    def setUp(self):
        self.buyer, self.seller, self.other = [User.objects.create_user(name)
                                               for name in ('buyerUI', 'sellerUI', 'otherUI')]
        Account.objects.create(user=self.buyer, total=100, available=100)
        self.product = Product.objects.create(seller=self.seller, price=30, title='二手耳机',
                                              condition='light_wear')
        self.order = create_order(buyer=self.buyer, product_id=self.product.pk)
        self.api = reverse('orders:order_detail', args=[self.order.pk])
        self.page = reverse('catalog:order-page', args=[self.order.pk])
        self.client.force_login(self.buyer)

    def detail(self, user):
        self.client.force_login(user)
        return self.client.get(self.api).json()

    def test_buyer_seller_and_outsider_have_different_capabilities(self):
        data = self.detail(self.buyer)
        self.assertEqual(data['viewer_role'], 'buyer')
        self.assertEqual(data['product_title'], self.product.title)
        self.assertEqual(data['actions'], ['pay', 'cancel'])
        self.assertIsNotNone(data['payment_deadline'])
        self.assertEqual(self.detail(self.seller)['actions'], [])
        self.assertEqual(self.detail(self.other), {'error': 'forbidden'})
        self.assertEqual(self.client.get(self.api).status_code, 403)
        missing = self.client.get(reverse('orders:order_detail', args=[uuid4()]))
        self.assertEqual(missing.status_code, 403)
        self.assertEqual(missing.content, self.client.get(self.api).content)
        self.assertNotContains(self.client.get(self.page), self.product.title)

    def test_disabled_gateway_and_expiry_do_not_offer_payment(self):
        for setting in ({'ENABLE_DEMO_GATEWAY': False}, {'IS_PRODUCTION': True},
                        {'PAYMENT_GATEWAY_SECRET': ''}):
            with self.subTest(setting=setting), self.settings(**setting):
                self.assertEqual(self.detail(self.buyer)['actions'], ['cancel'])
        Order.objects.filter(pk=self.order.pk).update(
            created_at=timezone.now() - PAYMENT_WINDOW - timedelta(seconds=1))
        result = self.detail(self.buyer)
        self.assertTrue(result['payment_expired'])
        self.assertEqual(result['actions'], ['cancel'])
        self.assertEqual(self.client.post(self.api + 'cancel/').status_code, 200)
        self.assertEqual(self.detail(self.buyer)['actions'], [])
        Product.objects.filter(pk=self.product.pk).update(status=Product.Status.WITHDRAWN, title='未发布修改')
        for participant in (self.buyer, self.seller):
            self.assertEqual(self.detail(participant)['product_title'], '二手耳机')

    def test_order_page_csrf_and_action_flow(self):
        def post(user, path, data=None):
            client = Client(enforce_csrf_checks=True)
            client.force_login(user)
            page = client.get(self.page)
            endpoint = self.api + path + '/'
            self.assertContains(page, f'data-url="{endpoint}"')
            token = re.search(r'<meta name="csrf-token" content="([^"]+)"', page.content.decode())[1]
            self.assertEqual(client.post(endpoint).status_code, 403)
            return client.post(endpoint, data=json.dumps(data or {}), content_type='application/json',
                               HTTP_X_CSRFTOKEN=token)

        self.assertEqual(post(self.buyer, 'demo-pay').status_code, 200)
        self.assertEqual(self.detail(self.seller)['actions'], ['ship', 'dispute'])
        self.assertEqual(self.detail(self.buyer)['actions'], ['dispute'])
        self.assertEqual(post(self.seller, 'ship', {'tracking_number': 'SF-123'}).status_code, 200)
        data = self.detail(self.buyer)
        self.assertEqual(data['tracking_number'], 'SF-123')
        self.assertIsNotNone(data['receipt_deadline'])
        self.assertEqual(data['actions'], ['confirm', 'dispute'])
        self.assertEqual(self.detail(self.seller)['actions'], ['dispute'])
        self.assertEqual(post(self.buyer, 'confirm').status_code, 200)
        self.assertEqual(self.detail(self.buyer)['actions'], [])
        self.assertEqual(self.detail(self.seller)['status'], OrderStatus.COMPLETED)

    def test_open_case_hides_trading_actions(self):
        self.client.post(self.api + 'demo-pay/')
        reason = '收到耳机后发现缺少配件'
        self.assertEqual(self.client.post(self.api + 'dispute/', {'reason': reason}).status_code, 201)
        for user in (self.buyer, self.seller):
            data = self.detail(user)
            self.assertEqual(data['dispute_reason'], reason)
            self.assertEqual(data['dispute'], 'open')
            self.assertIsNone(data['receipt_deadline'])
            self.assertEqual(data['actions'], [])
        self.assertNotIn('dispute_reason', self.detail(self.other))

    def test_previous_participant_with_audit_role_has_no_write_controls(self):
        Membership.objects.update_or_create(user=self.buyer, defaults={'role': Membership.Role.AUDITOR})
        self.assertEqual(self.detail(self.buyer)['actions'], [])
        self.assertEqual(self.client.post(self.api + 'cancel/').status_code, 403)

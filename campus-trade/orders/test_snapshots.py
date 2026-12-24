"""从买家看见的挂牌版本到订单快照，覆盖拒单、成功、取消及再次出售。"""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.ledger import LedgerEntry
from accounts.models import Account
from catalog.models import Product
from orders.models import Order, OrderSnapshot, OrderStatus
from orders.services.ordering import create_order
from orders.snapshots import listing_version


class SnapshotTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.seller = users.create_user('seller-snap')
        self.buyer = users.create_user('buyer-snap')
        self.account = Account.objects.create(user=self.buyer, available=100, total=100)
        self.product = Product.objects.create(
            seller=self.seller, price='25.50', title='旧书', description='第 2 页有笔记',
            condition='light_wear', category='books', campus='闵行',
            photo='products/cover.jpg', detail_photo_1='products/page.jpg',
            detail_photo_2='products/back.jpg',
        )
        self.listing = reverse('catalog:product-detail', args=[self.product.pk])
        self.client.force_login(self.buyer)

    def submit(self, **data):
        return self.client.post(reverse('orders:order_create'),
                                {'product_id': self.product.pk, **data},
                                content_type='application/json')

    def assert_no_purchase(self):
        self.account.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.account.available, self.account.frozen), (100, 0))
        self.assertEqual(self.product.status, Product.Status.ON_SALE)
        self.assertFalse(Order.objects.exists())
        self.assertFalse(OrderSnapshot.objects.exists())
        self.assertFalse(LedgerEntry.objects.filter(kind='freeze').exists())

    def test_price_change_needs_another_confirmation_before_freezing(self):
        page = self.client.get(self.listing)
        shown = page.context['listing_version']
        self.assertContains(page, f'data-listing-version="{shown}"')
        self.assertContains(page, 'id="confirm-order"')
        Product.objects.filter(pk=self.product.pk).update(price='35.50')
        response = self.submit(listing_version=shown, amount='35.50')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error'], 'listing_changed')
        self.assertEqual(response.json()['current_price'], '35.50')
        self.assertNotIn('listing_version', response.json())
        self.assert_no_purchase()
        current = self.client.get(self.listing).context['listing_version']
        accepted = self.submit(listing_version=current, amount='0.01')
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(accepted.json()['amount'], '35.50')
        self.account.refresh_from_db()
        self.assertEqual(self.account.frozen, Decimal('35.50'))

    def test_missing_malformed_and_other_listing_versions_cannot_place_order(self):
        other = Product.objects.create(seller=self.seller, price='25.50', title='另一本书',
                                       condition='new')
        for token in ({}, {'listing_version': None}, {'listing_version': []},
                      {'listing_version': 'x' * 64}, {'listing_version': '中' * 64},
                      {'listing_version': listing_version(other)}):
            with self.subTest(token=token):
                rejected = self.submit(**token)
                self.assertEqual(rejected.status_code, 409)
                self.assertEqual(rejected.json()['error'], 'listing_changed')
        self.assert_no_purchase()

    def test_price_decrease_description_and_photo_edits_also_require_review(self):
        for change in ({'price': '20.00'}, {'description': '缺页'}, {'title': '另一本书'},
                       {'detail_photo_1': 'products/replacement.jpg'}, {'condition': 'damaged'}):
            with self.subTest(change=change):
                seen = self.client.get(self.listing).context['listing_version']
                Product.objects.filter(pk=self.product.pk).update(**change)
                self.assertEqual(self.submit(listing_version=seen).status_code, 409)
                self.assert_no_purchase()

    def test_first_purchase_retains_exact_photos_and_text_after_resale(self):
        page = self.client.get(self.listing)
        ident = self.submit(listing_version=page.context['listing_version']).json()['id']
        detail_url = reverse('orders:order_detail', args=[ident])
        self.assertEqual(self.client.post(reverse('orders:cancel', args=[ident])).status_code, 200)
        Product.objects.filter(pk=self.product.pk).update(
            price='13.00', title='后续挂牌', description='新版描述', photo='products/new.jpg',
            detail_photo_1='', detail_photo_2='', campus='徐汇')
        for user, tab in [(self.buyer, 'purchases'), (self.seller, 'sales')]:
            self.client.force_login(user)
            history = self.client.get(reverse('accounts:mine'), {'tab': tab})
            self.assertContains(history, '旧书')
            self.assertNotContains(history, '后续挂牌')
            data = self.client.get(detail_url).json()
            self.assertEqual(data['amount'], '25.50')
            self.assertEqual(data['snapshot'], {
                'title': '旧书', 'description': '第 2 页有笔记', 'condition': '轻微使用痕迹',
                'category': '图书文具', 'campus': '闵行', 'photos': page.context['gallery'],
            })
            self.assertTrue(data['product_photo'].endswith('/products/cover.jpg'))
        self.client.force_login(self.buyer)
        second = self.submit(listing_version=self.client.get(self.listing).context['listing_version'])
        self.assertEqual(second.status_code, 201)
        self.assertEqual(OrderSnapshot.objects.get(pk=second.json()['id']).title, '后续挂牌')
        self.assertEqual(self.client.get(detail_url).json()['snapshot']['title'], '旧书')
        self.client.force_login(get_user_model().objects.create_user('outsider-snap'))
        self.assertEqual(self.client.get(detail_url).json(), {'error': 'forbidden'})

    def test_snapshot_write_failure_rolls_back_balance_and_listing(self):
        with patch.object(OrderSnapshot, 'capture', side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                create_order(buyer=self.buyer, product_id=self.product.pk)
        self.assert_no_purchase()

    def test_database_rejects_snapshot_and_transaction_terms_changes(self):
        order = create_order(buyer=self.buyer, product_id=self.product.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrderSnapshot.objects.filter(pk=order.pk).update(title='改写')
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrderSnapshot.objects.filter(pk=order.pk).delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.filter(pk=order.pk).update(amount_snapshot='1.00')
        self.assertEqual(OrderSnapshot.objects.get(pk=order.pk).title, '旧书')

    def test_legacy_cancelled_order_does_not_expose_new_listing(self):
        legacy = Order.objects.create(buyer=self.buyer, seller=self.seller, product=self.product,
                                      status=OrderStatus.CANCELLED, amount_snapshot='30.00')
        result = self.client.get(reverse('orders:order_detail', args=[legacy.pk])).json()
        self.assertIsNone(result['snapshot'])
        self.assertIsNone(result['product_title'])
        self.assertIsNone(result['product_photo'])
        self.assertNotContains(self.client.get(reverse('accounts:mine'), {'tab': 'purchases'}), '旧书')

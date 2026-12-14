from django.test import TestCase
from django.urls import reverse
from .tests import make_product, make_seller


class DetailPresentationTests(TestCase):
    def setUp(self):
        self.seller = make_seller()
        self.product = make_product(self.seller, category='digital')
        self.url = reverse('catalog:product-detail', args=[self.product.pk])

    def test_no_photo_does_not_open_an_empty_dialog(self):
        page = self.client.get(self.url)
        self.assertContains(page, '暂无照片')
        self.assertNotContains(page, 'id="viewer"')

    def test_uploaded_photo_is_preserved(self):
        self.product.photo = 'products/2026/12/one.jpg'
        self.product.save()
        page = self.client.get(self.url)
        self.assertEqual(page.context['gallery'], [self.product.photo.url])
        self.assertContains(page, 'id="viewer"')
        self.assertNotContains(page, 'class="thumbs"')

    def test_related_products_are_available_and_in_category(self):
        make_product(self.seller, category='digital', status='delisted', title='已撤回')
        make_product(self.seller, category='room', title='台灯')
        others = [make_product(self.seller, category='digital') for _ in range(5)]
        page = self.client.get(self.url)
        self.assertEqual(list(page.context['similar']), others[::-1][:4])

    def test_unavailable_anonymous_listing_has_no_checkout_link(self):
        self.product.status = 'delisted'
        self.product.save()
        page = self.client.get(self.url)
        self.assertContains(page, '该商品已下架')
        self.assertNotContains(page, '登录后下单')

from io import BytesIO
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .models import Product
from .tests import make_seller


class EditorTests(TestCase):
    def setUp(self):
        self.user = make_seller()
        self.client.force_login(self.user)
        self.url = reverse("catalog:product-create")
        self.data = dict(title="羽毛球拍", price="60.00", condition="like_new", category="sport")

    def test_editor_conditions_follow_model(self):
        page = self.client.get(self.url)
        self.assertContains(page, 'type="radio" name="condition"', count=len(Product.Condition.choices))
        for value, label in Product.Condition.choices:
            self.assertContains(page, f'value="{value}"')
            self.assertContains(page, label)

    def test_failed_post_preserves_choices(self):
        page = self.client.post(self.url, {**self.data, "price": "0"})
        self.assertContains(page, 'value="like_new" required checked')
        self.assertContains(page, 'value="sport" selected')
        self.assertFalse(Product.objects.exists())

    def test_publish_picture(self):
        image = BytesIO()
        Image.new("RGB", (80, 50), "red").save(image, format="PNG")
        upload = SimpleUploadedFile("item.png", image.getvalue(), content_type="image/png")
        with TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            result = self.client.post(self.url, {**self.data, "photo": upload})
            self.assertRedirects(result, reverse("catalog:product-list"))
            item = Product.objects.get()
            self.assertEqual((item.seller, item.condition, item.category), (self.user, "like_new", "sport"))
            with Image.open(item.photo.path) as stored:
                self.assertEqual((stored.size, stored.format), ((80, 50), "JPEG"))

    def test_unreadable_picture_shows_error(self):
        invalid = SimpleUploadedFile("broken.png", b"invalid", content_type="image/png")
        page = self.client.post(self.url, {**self.data, "photo": invalid})
        self.assertContains(page, "无法读取图片")
        self.assertFalse(Product.objects.exists())

    def test_three_images_keep_and_promote_existing_files(self):
        def upload(color):
            image = BytesIO()
            Image.new('RGB', (60, 60), color).save(image, format='PNG')
            return SimpleUploadedFile('view.png', image.getvalue(), content_type='image/png')

        with TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            self.assertEqual(self.client.post(self.url, {
                **self.data, 'photo': upload('red'), 'detail_photo_1': upload('blue'),
                'detail_photo_2': upload('green'),
            }).status_code, 302)
            product = Product.objects.get()
            edit = reverse("catalog:product-edit", args=[product.pk])
            detail = reverse("catalog:product-detail", args=[product.pk])
            urls = self.client.get(detail).context['gallery']
            self.assertEqual(len(set(urls)), 3)
            self.assertEqual(self.client.post(edit, self.data).status_code, 302)
            self.assertEqual(self.client.get(detail).context['gallery'], urls)
            self.client.post(edit, {**self.data, 'remove_photo': '1'})
            self.assertEqual(self.client.get(detail).context['gallery'], urls[1:])
            self.client.post(edit, {**self.data, 'remove_photo': '1', 'remove_detail_photo_1': '1'})
            self.assertEqual(self.client.get(detail).context['gallery'], [])

    def test_invalid_details_cannot_publish(self):
        page = self.client.post(self.url, {**self.data, 'detail_photo_2': SimpleUploadedFile('bad.png', b'x')})
        self.assertContains(page, '无法读取图片')
        self.assertFalse(Product.objects.exists())

from django.contrib.auth import get_user_model
from django.test import TestCase
from .models import Product
from .forms import ProductForm

class CategoriesTest(TestCase):
    def test_filter_and_search(self):
        user = get_user_model().objects.create_user("seller")
        for cat in ("books", "phone"):
            Product.objects.create(title="校园"+cat, seller=user, condition="new", category=cat, price=12)
        page = self.client.get("/", {"q":"校园", "category":"books"})
        self.assertEqual([p.title for p in page.context["products"]], ["校园books"])
        self.assertEqual(self.client.get("/", {"category":"bad"}).context["paginator"].count, 2)

    def test_post_category(self):
        fields = dict(title="台灯", price="12", condition="new")
        self.assertTrue(ProductForm(dict(fields, category="room")).is_valid())
        self.assertFalse(ProductForm(dict(fields, category="bad")).is_valid())
        self.assertTrue(ProductForm(fields).is_valid())

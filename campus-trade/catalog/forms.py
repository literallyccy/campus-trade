from django import forms

from .models import Product


class ProductForm(forms.ModelForm):
    """发布商品的表单。

    故意不包含 seller 与 status：卖家由视图取自 request.user，状态由模型默认为在售，
    因此请求体中的身份或状态字段不会生效（SEC: T-12 SR-04）。
    """

    class Meta:
        model = Product
        fields = ["title", "price", "description", "condition"]

from io import BytesIO
from uuid import uuid4

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Product


class ProductForm(forms.ModelForm):
    """发布商品的表单。

    故意不包含 seller 与 status：卖家由视图取自 request.user，状态由模型默认为在售，
    因此请求体中的身份或状态字段不会生效（SEC: T-12 SR-04）。
    """

    photo = forms.FileField(label="实物照片", required=False, widget=forms.FileInput(
        attrs={"accept": "image/jpeg,image/png,image/webp", "aria-describedby": "photo-help"}
    ))

    category = forms.ChoiceField(label="分类", choices=Product.CATEGORIES, required=False, initial="other")

    def clean_category(self):
        return self.cleaned_data.get("category") or "other"

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        if not upload:
            return None
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("图片超过 5 MB，请压缩后重新选择。")
        try:
            with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as source:
                if source.width * source.height > 24_000_000:
                    raise forms.ValidationError("图片分辨率过高，请缩小后重新选择。")
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                output = BytesIO()
                image.save(output, format="JPEG", quality=85)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            raise forms.ValidationError("无法读取图片，请选择有效的 JPG、PNG 或 WebP 照片。") from exc
        return ContentFile(output.getvalue(), name=f"{uuid4().hex}.jpg")

    class Meta:
        model = Product
        fields = ["title", "price", "description", "condition", "category", "photo"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "例如：九成新通勤自行车"}),
            "price": forms.NumberInput(attrs={"placeholder": "0.00", "inputmode": "decimal", "min": "0.01", "max": "99999999.99"}),
            "description": forms.Textarea(attrs={"rows": 4, "maxlength": 2000, "placeholder": "用了多久？有没有磨损或需要说明的地方？"}),
        }


class ProductEditForm(ProductForm):
    """编辑商品的表单：与发布表单相同的校验，但没有上传新照片时保留原照片。

    编辑时文件字段会把原照片当作表单值，若照搬发布表单的处理会每次编辑都重新压缩
    并另存原照片；这里只在确实上传了新文件时才进行处理。
    """

    def clean_photo(self):
        if "photo" not in self.files:
            return self.cleaned_data.get("photo")
        return super().clean_photo()

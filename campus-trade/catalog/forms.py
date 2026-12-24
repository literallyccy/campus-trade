from io import BytesIO
from uuid import uuid4

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Product


PHOTO_FIELDS = ("photo", "detail_photo_1", "detail_photo_2")


class ListingPhotoField(forms.FileField):
    """仅处理新上传的文件，保留原文件时不从存储读取或重复压缩。"""

    def __init__(self, label):
        super().__init__(label=label, required=False, widget=forms.FileInput(attrs={
            "accept": "image/jpeg,image/png,image/webp",
            "aria-label": label,
            "aria-describedby": "photo-help",
        }))

    def clean(self, data, initial=None):
        upload = super().clean(data, initial)
        if not data:
            return upload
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


class ProductForm(forms.ModelForm):
    """发布商品的表单。

    故意不包含 seller 与 status：卖家由视图取自 request.user，状态由模型默认为在售，
    因此请求体中的身份或状态字段不会生效（SEC: T-12 SR-04）。
    """

    photo = ListingPhotoField("封面照片")
    detail_photo_1 = ListingPhotoField("细节图 1")
    detail_photo_2 = ListingPhotoField("细节图 2")
    category = forms.ChoiceField(label="分类", choices=Product.CATEGORIES, required=False, initial="other")

    @property
    def photo_fields(self):
        return [self[name] for name in PHOTO_FIELDS]

    def clean_category(self):
        return self.cleaned_data.get("category") or "other"

    def clean(self):
        cleaned = super().clean()
        if set(self.files).difference(PHOTO_FIELDS) or (
            hasattr(self.files, "getlist") and any(len(self.files.getlist(name)) > 1 for name in self.files)
        ):
            raise forms.ValidationError("最多上传三张照片，每个位置请选择一张。")
        if not all(name in cleaned for name in PHOTO_FIELDS):
            return cleaned
        # 每次按照片位置处理替换或移除。保留的首张照片始终作为封面。
        photos = []
        for name in PHOTO_FIELDS:
            if self.data.get(f"remove_{name}") == "1":
                if name in self.files:
                    self.add_error(name, "请勿同时更换和移除同一张照片。")
                    return cleaned
            elif cleaned[name]:
                photos.append(cleaned[name])
        for index, name in enumerate(PHOTO_FIELDS):
            cleaned[name] = photos[index] if index < len(photos) else ""
        return cleaned

    class Meta:
        model = Product
        fields = ["title", "price", "description", "condition", "category", *PHOTO_FIELDS]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "例如：九成新通勤自行车"}),
            "price": forms.NumberInput(attrs={"placeholder": "0.00", "inputmode": "decimal", "min": "0.01", "max": "99999999.99"}),
            "description": forms.Textarea(attrs={"rows": 4, "maxlength": 2000, "placeholder": "用了多久？有没有磨损或需要说明的地方？"}),
        }


class ProductEditForm(ProductForm):
    """编辑和发布使用相同的校验，编辑时从实例取得已保存的照片。"""

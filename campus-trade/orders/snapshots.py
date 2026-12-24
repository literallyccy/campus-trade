"""下单前核对挂牌版本，下单后只读取该笔交易的原始商品信息。"""
import json
from decimal import Decimal
from pathlib import PurePosixPath

from django.db import models
from django.utils.crypto import salted_hmac


def gallery_names(product):
    """保留详情页实际展示的照片顺序。存储路径不含域名或临时签名。"""
    if not product.photo:
        return []
    details = [image.name for image in (product.detail_photo_1, product.detail_photo_2) if image]
    cover = product.photo.name
    if details:
        return [cover, *details]
    path = PurePosixPath(cover)
    if path.parent == PurePosixPath('products/market100'):
        folder = path.parent / 'gallery' / path.stem
        names = [str(folder / f'{index}.webp') for index in (1, 2, 3)]
        return [name for name in names if product.photo.storage.exists(name)] or [cover]
    return [cover]


def listing_version(product, *, photos=None):
    """使用同一份挂牌字段生成版本标识。即使批量改价未更新修改时间也能识别。"""
    content = [
        product.pk, product.seller_id, format(Decimal(str(product.price)), '.2f'),
        product.title, product.description, product.condition, product.category, product.campus,
        product.photo.name or '', gallery_names(product) if photos is None else photos,
        product.updated_at.isoformat(),
    ]
    return salted_hmac('orders.listing.v1', json.dumps(content), algorithm='sha256').hexdigest()


class OrderSnapshot(models.Model):
    """商品快照与订单同事务写入，金额、交易双方沿用订单自身的不可变字段。"""

    order = models.OneToOneField('orders.Order', primary_key=True, related_name='snapshot',
                                 on_delete=models.PROTECT)
    title = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=32)
    condition = models.CharField(max_length=32)
    campus = models.CharField(max_length=32, blank=True)
    # 上传后替换照片使用新路径，原文件继续提供给历史订单。
    photo = models.ImageField(blank=True)
    gallery = models.JSONField(default=list)

    @property
    def gallery_urls(self):
        return [self.photo.storage.url(name) for name in self.gallery]

    @classmethod
    def capture(cls, order, product, photos):
        return cls.objects.create(
            order=order, title=product.title, description=product.description,
            category=product.get_category_display(), condition=product.get_condition_display(),
            campus=product.campus, photo=product.photo.name or '', gallery=photos,
        )

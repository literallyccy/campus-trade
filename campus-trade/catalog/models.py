from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxLengthValidator, MinValueValidator
from django.db import models


class Product(models.Model):
    """二手商品。

    `price` 是下单时写入订单金额快照的唯一来源（服务端取价，忽略请求体金额）。
    SEC: T-02 SR-06 —— 订单金额只能从本表读取，不得信任客户端传入的价格。
    """

    CATEGORIES = (
        ('books', '图书文具'),
        ('computer', '电脑平板'),
        ('phone', '手机'),
        ('sound', '音频'),
        ('digital', '数码配件'),
        ('ride', '骑行'),
        ('room', '宿舍生活'),
        ('sport', '运动'),
        ('wear', '服饰'),
        ('bags', '鞋包'),
        ('other', '其他'),
    )
    category = models.CharField("分类", max_length=16, choices=CATEGORIES, default="other")
    # 校区分区（FR-11）：由服务端按卖家所属校区写入，空值表示未分区。
    campus = models.CharField("校区", max_length=32, blank=True, db_index=True)

    class Condition(models.TextChoices):
        NEW = "new", "全新"
        LIKE_NEW = "like_new", "几乎全新"
        LIGHT_WEAR = "light_wear", "轻微使用痕迹"
        HEAVY_WEAR = "heavy_wear", "明显使用痕迹"
        DAMAGED = "damaged", "有瑕疵或破损"

    class Status(models.TextChoices):
        ON_SALE = "on_sale", "在售"
        DELISTED = "delisted", "已下架"
        WITHDRAWN = "withdrawn", "已撤回"

    # 删除卖家前必须先处理其商品，避免订单快照失去来源。
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="products",
        verbose_name="卖家",
    )
    title = models.CharField("标题", max_length=100)
    # 描述按原文保存，渲染时由模板自动转义（SEC: T-04 SR-14）。
    photo = models.ImageField("实物照片", upload_to="products/%Y/%m/", blank=True)
    detail_photo_1 = models.ImageField("细节图 1", upload_to="products/%Y/%m/", blank=True)
    detail_photo_2 = models.ImageField("细节图 2", upload_to="products/%Y/%m/", blank=True)
    description = models.TextField("描述", blank=True, validators=[MaxLengthValidator(2000)])
    # 金额用 Decimal，禁止浮点；必须为正数，并由数据库检查约束兜底。
    price = models.DecimalField(
        "价格",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    condition = models.CharField("成色", max_length=20, choices=Condition.choices)
    status = models.CharField(
        "状态", max_length=20, choices=Status.choices, default=Status.ON_SALE, db_index=True
    )
    created_at = models.DateTimeField("发布时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "商品"
        verbose_name_plural = "商品"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(check=models.Q(price__gt=0), name="catalog_product_price_positive"),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_on_sale(self) -> bool:
        return self.status == self.Status.ON_SALE

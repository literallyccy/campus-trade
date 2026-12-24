"""订单模型与支付回调幂等表。

设计要点：
    - 主键用 UUID（SR-18）：自增 ID 能被暴力遍历，订单号是可枚举的敏感信息。
    - 金额用 amount_snapshot（SR-06）：下单那一刻从商品表读出来存下，
      之后商品改价也不影响这笔订单。请求体里带的金额一律忽略。
    - 回调表用 idempotency_key 唯一索引（SR-08）：唯一索引是数据库层面的
      硬约束，靠它挡住"同一笔支付被重复投递"，比在代码里先查后插可靠。
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class OrderStatus(models.TextChoices):
    """订单状态。

    不做成散落的字符串常量，是因为状态机的合法性判断要靠它——
    见 order_flow.py 里的 ALLOWED_TRANSITIONS。
    """
    PENDING_PAYMENT = 'pending_payment', '待支付'
    PAID = 'paid', '已支付'
    SHIPPED = 'shipped', '已发货'
    COMPLETED = 'completed', '已完成'
    DISPUTED = 'disputed', '争议中'
    REFUNDED = 'refunded', '已退款'
    CANCELLED = 'cancelled', '已取消'


class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # 每条挂牌对应一件实物；历史订单没有可可靠回填的商品 ID。
    product = models.ForeignKey("catalog.Product", null=True, on_delete=models.PROTECT, related_name="orders")
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='orders_as_buyer', verbose_name='买家',
    )
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='orders_as_seller', verbose_name='卖家',
    )
    # 服务端价格快照：下单时从商品表读取，绝不采用请求体里的金额
    amount_snapshot = models.DecimalField('订单金额', max_digits=12, decimal_places=2)
    status = models.CharField(
        '状态', max_length=20, choices=OrderStatus.choices,
        default=OrderStatus.PENDING_PAYMENT, db_index=True,
    )
    tracking_number = models.CharField(max_length=64, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = '订单'
        verbose_name_plural = '订单'
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['product'], condition=~models.Q(status='cancelled'),
                                               name='one_non_cancelled_order_per_product')]
        indexes = [
            models.Index(fields=['created_at'], condition=models.Q(status='pending_payment'), name='order_pending_age'),
            models.Index(fields=['seller', 'status']),
            models.Index(fields=['buyer', 'status']),
        ]

    def __str__(self):
        return f'订单 {str(self.id)[:8]} [{self.get_status_display()}] {self.amount_snapshot}'


class PaymentCallback(models.Model):
    """支付网关回调记录，用来实现幂等。

    为什么单独建表而不是只记在订单上：
        一笔订单可能收到多次不同用途的回调，而且幂等键应该由网关在**整个平台范围内**唯一，
        不只是"同一订单内唯一"。放订单上做不了这个约束。

    为什么 idempotency_key 必须是 unique：
        靠"先 SELECT 查有没有，没有就 INSERT"来防重复，在并发下是无效的——
        两个请求可以同时查到"没有"，然后都插入成功。只有数据库的唯一索引能真正挡住，
        第二个插入会抛 IntegrityError，我们捕获它当作"已处理过"。
        详见 payment.py::handle_callback()。
    """
    idempotency_key = models.CharField('幂等键', max_length=128, unique=True)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='callbacks', verbose_name='订单')
    payload = models.JSONField('原始报文', default=dict)
    created_at = models.DateTimeField('接收时间', auto_now_add=True)

    class Meta:
        verbose_name = '支付回调'
        verbose_name_plural = '支付回调'
        ordering = ['-created_at']

    def __str__(self):
        return f'回调 {self.idempotency_key[:16]}'

    
class OrderSubmissionWindow(models.Model):
    buyer = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    timestamps = models.JSONField(default=list)


class Dispute(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', '待复核'
        MANUAL = 'manual', '待人工处理'
        RESOLVED = 'resolved', '已裁决'

    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name='dispute')
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    opened_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    resolved_at = models.DateTimeField(null=True)
    review_round = models.PositiveIntegerField(default=1)


class Vote(models.Model):
    class Decision(models.TextChoices):
        RELEASE = 'release', '放款'
        REFUND = 'refund', '退款'

    dispute = models.ForeignKey(Dispute, on_delete=models.PROTECT, related_name='votes')
    arbitrator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=8, choices=Decision.choices)
    reason = models.CharField(max_length=500, blank=True)  # 历史投票无理由，新投票在服务层必填。
    created_at = models.DateTimeField(auto_now_add=True)
    review_round = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['dispute', 'review_round', 'arbitrator'],
                                    name='one_vote_per_review'),
            models.CheckConstraint(condition=models.Q(decision__in=['release', 'refund']),
                                   name='valid_vote_decision'),
        ]


class TopUp(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    credited_at = models.DateTimeField(null=True)
    nonce = models.CharField(max_length=128, unique=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'request_id'], name='topup_request_once'),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='positive_topup'),
            models.CheckConstraint(condition=(
                models.Q(credited_at__isnull=True, nonce__isnull=True) |
                models.Q(credited_at__isnull=False, nonce__isnull=False)
            ), name='topup_credit_has_nonce'),
        ]


from .evidence import Evidence  # noqa: E402,F401
from .snapshots import OrderSnapshot  # noqa: E402,F401

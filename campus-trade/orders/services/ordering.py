"""下单：冻结买家额度并生成订单（SR-06 / SR-11 / SR-10 的下单侧）。

一笔下单要做三件事，且必须同生共死：

    1. 读商品挂牌价与卖家（金额的唯一来源）
    2. 买家账户  可用 -金额，冻结 +金额，总额不变
    3. 写出订单  状态 pending_payment，金额 = 商品价快照

任何一步单独成功，账就错了：冻结了钱却没生成订单，钱就悬在半空；
生成了订单却没冻结钱，买家可以拿同一笔余额买第二件。

为什么金额不用请求体里的值（SR-06）：
    客户端能改请求体，改不了服务端读到的商品价。所以 `claimed_amount`
    参数只是为了在响应里说明"我们收到了你报的金额，但不采信"，真正的
    金额只从 Product.price 取。这是最经典的参数篡改攻击面。

加锁顺序：
    商品行 -> 买家账户行。两个资源都先拿锁再读，读到的值才可信。
    settlement.py 的顺序是 订单行 -> 账户行（按 user_id 升序），两者都遵守
    "先业务实体、后账户"的同一条规则，不会与结算互相锁死。

为什么这里也要 select_for_update（不是只有确认收货才需要）：
    买家余额 100，同时发起两笔 60 元的订单。不加锁的话两个事务都能读到
    available=100 并各自通过余额校验，最后冻结 120——余额被透支成负数。
    锁住账户行，第二个事务必须等第一个提交后再读，读到 40，直接失败。
"""
from decimal import Decimal

from django.db import transaction
from django.utils.crypto import constant_time_compare

from core import audit

from accounts.models import Account, InsufficientBalance
from catalog.models import Product
from orders.models import Order, OrderStatus
from orders.snapshots import OrderSnapshot, gallery_names, listing_version


class ProductNotFound(Exception):
    """商品不存在，上层映射为 404。"""


class ProductUnavailable(Exception):
    """商品已下架，上层映射为 409。"""


class OwnProduct(Exception):
    """卖家不能购买自己的商品。"""


class BalanceTooLow(Exception):
    """可用余额不足，上层映射为 400。"""


class ListingChanged(Exception):
    """要求买家重新打开详情确认，不为旧页面自动接受新价格。"""

    def __init__(self, price):
        self.price = price
        super().__init__('商品信息有变化，请刷新后重新确认。')


@transaction.atomic
def create_order(*, buyer, product_id, claimed_amount=None, expected_version=None) -> Order:
    """按商品挂牌价下一单，成功返回待支付订单。

    抛 ProductNotFound / ProductUnavailable / BalanceTooLow 时，
    事务整体回滚，不会留下孤儿订单，买家余额也不会有任何变化。
    """
    # 1. 锁住商品行再读取：防止读到价钱的瞬间商品被改价或下架
    try:
        product = Product.objects.select_for_update().get(pk=product_id)
    except (Product.DoesNotExist, ValueError, TypeError):
        raise ProductNotFound(f'商品不存在：{product_id}')

    if product.seller_id == buyer.pk:
        raise OwnProduct

    if product.status != Product.Status.ON_SALE or Order.objects.filter(product=product).exclude(status=OrderStatus.CANCELLED).exists():
        raise ProductUnavailable(f'商品 {product.id} 已下架，不能下单')

    # 网页/API 必须显式传版本，只有内部直接按现价建单时可省略。
    # 与卖家编辑共用商品行锁，核对通过后至事务完成前挂牌不会再改变。
    photos = gallery_names(product)
    if expected_version is not None and (
        not isinstance(expected_version, str) or len(expected_version) != 64
        or not expected_version.isascii()
        or not constant_time_compare(expected_version, listing_version(product, photos=photos))
    ):
        raise ListingChanged(product.price)

    # 2. 锁住买家账户行，再校验余额
    account = (
        Account.objects.select_for_update().filter(user=buyer).first()
    )
    if account is None:
        # 没有账户等价于余额为 0，按余额不足处理，不泄露"此人没开户"
        raise BalanceTooLow('买家账户不存在')

    amount = product.price

    try:
        account.freeze(amount)  # 内部会校验不变式，可用为负则抛 InsufficientBalance
    except InsufficientBalance as exc:
        raise BalanceTooLow(str(exc))
    account.save()

    # 3. 生成订单：金额取自商品快照，请求体里的 claimed_amount 不参与任何计算
    order = Order.objects.create(
        product=product,
        buyer=buyer,
        seller=product.seller,
        amount_snapshot=amount,
        status=OrderStatus.PENDING_PAYMENT,
    )
    OrderSnapshot.capture(order, product, photos)
    product.status = Product.Status.DELISTED
    product.save(update_fields=["status"])
    audit.order_event(order, "order.create", actor=buyer)
    return order


def describe_amount(claimed_amount):
    """把客户端报的金额规整成字符串，仅用于日志/排障，绝不写库。"""
    if claimed_amount is None:
        return None
    try:
        return str(Decimal(str(claimed_amount)))
    except Exception:
        return repr(claimed_amount)

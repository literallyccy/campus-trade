"""支付回调处理：验签（A2）与幂等（A3）。

这个模块只做两件事，但它们决定了平台会不会被白嫖：

    验签    证明"这条回调确实是支付网关发的"，而不是任何人手搓出来的
    幂等    证明"同一条回调不管来多少次，只处理一次"

两道防线缺一不可：
    只有验签  -> 攻击者截获一条合法报文后原样重放，照样重复处理
    只有幂等  -> 攻击者自己编一个 nonce，伪造"支付成功"，幂等键永远是新的一次

注意本模块**不修改任何余额**。钱在下单时冻结，回调只把订单从待支付改为已支付。
"""
import hashlib
import hmac
import json
import time
from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from orders.services.expiry import PAYMENT_WINDOW
from .order_flow import advance_locked

from orders.models import Order, OrderStatus, PaymentCallback

# ---------------------------------------------------------------------------
# 异常：不同原因要用不同异常，否则日志里看不出是被哪种攻击打中的
# ---------------------------------------------------------------------------
class CallbackRejected(Exception):
    """回调被拒绝的基类。上层通常映射为 HTTP 400。"""


class InvalidCallback(CallbackRejected):
    """回调字段不符合接口约定。"""


class SignatureInvalid(CallbackRejected):
    """签名不匹配——报文被篡改，或者根本不是网关发的。"""


class TimestampExpired(CallbackRejected):
    """时间戳超出允许窗口——可能是重放旧的合法报文。"""


class AmountMismatch(CallbackRejected):
    """回调声明的金额与订单快照不一致。"""


class OrderNotFound(CallbackRejected):
    """订单不存在。"""


class NonceConflict(CallbackRejected):
    """同一个幂等键被用于不同订单——不是重复投递，是一次冲突，必须拒绝。"""


class IllegalOrderState(CallbackRejected):
    """首次到达的合法回调，但订单已不在待支付状态——拒绝，且整条回滚。"""


# ---------------------------------------------------------------------------
# 签名
# ---------------------------------------------------------------------------
def compute_signature(body: str, timestamp: str, nonce: str) -> str:
    """计算 HMAC-SHA256 签名。

    参与签名的内容 = 报文 + 时间戳 + nonce。

    为什么时间戳和 nonce 也要签进去：
        如果只对 body 签名，攻击者可以保留 body 和签名不动，
        只改时间戳，就绕过了时间窗口检查。三者必须绑在一起。
    """
    secret = settings.PAYMENT_GATEWAY_SECRET
    if not secret:
        # 配置缺失时直接炸掉，而不是用空密钥继续算——
        # 空密钥算出来的签名任何人都会算，等于没有验签。
        raise RuntimeError('未配置 PAYMENT_GATEWAY_SECRET 环境变量')

    message = f'{body}{timestamp}{nonce}'.encode('utf-8')
    return hmac.new(secret.encode('utf-8'), message, hashlib.sha256).hexdigest()


def verify_callback(*, body: str, timestamp: str, nonce: str, signature: str) -> None:
    """验签。任何一项不通过就抛异常，调用方不得继续记账。"""
    # 第一步：时间窗口
    # 放在签名之前，是因为对过期报文做 HMAC 是白费算力，攻击者可以拿它打满 CPU。
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        raise TimestampExpired(f'时间戳格式非法：{timestamp!r}')

    drift = abs(int(time.time()) - ts)
    if drift > settings.PAYMENT_CALLBACK_TOLERANCE:
        raise TimestampExpired(f'时间戳偏移 {drift}s，超出允许的 {settings.PAYMENT_CALLBACK_TOLERANCE}s')

    # 第二步：签名
    expected = compute_signature(body, timestamp, nonce)
    # 必须用 compare_digest，不能用 ==：
    # 普通字符串比较在第一个不同字节就返回，攻击者能靠响应时间差
    # 一个字节一个字节地把正确签名猜出来（时序攻击）。
    if not signature or not signature.isascii() or not hmac.compare_digest(expected, signature):
        raise SignatureInvalid('签名校验失败')


# ---------------------------------------------------------------------------
# 处理
# ---------------------------------------------------------------------------
@transaction.atomic
def handle_callback(*, body: str, timestamp: str, nonce: str, signature: str) -> dict:
    """处理一条支付回调，返回处理结果。

    返回值里的 status 有三种：
        processed   第一次收到，已经记账
        duplicate   幂等命中，什么都没做
    两种都应当返回 HTTP 200——对网关来说，"重复投递"不是错误。

    整个函数包在一个事务里：记账和改订单状态必须同生共死。
    """
    # ---- 1. 验签：不通过立刻抛，后面一行都不会执行 ----
    verify_callback(body=body, timestamp=timestamp, nonce=nonce, signature=signature)

    max_nonce_length = PaymentCallback._meta.get_field('idempotency_key').max_length
    if not nonce.strip() or len(nonce) > max_nonce_length:
        raise InvalidCallback()
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get('order_id'), str):
            raise InvalidCallback()
        order_id = UUID(payload['order_id'])
    except (ValueError, RecursionError) as exc:
        raise InvalidCallback() from exc
    claimed_amount = payload.get('amount')

    try:
        order = Order.objects.select_for_update().get(id=order_id)
    except Order.DoesNotExist:
        raise OrderNotFound(f'订单不存在：{order_id}')

    # ---- 2. 金额以订单快照为准，不接受回调里的数字 ----
    # 回调里的 amount 只用来核对，不作为入账依据。
    # 否则攻击者伪造一条"订单 199，实付 99999"，平台就凭空多记一笔。
    if str(claimed_amount) != str(order.amount_snapshot):
        raise AmountMismatch(f'回调金额 {claimed_amount} 与订单快照 {order.amount_snapshot} 不一致')

    if order.status == OrderStatus.PENDING_PAYMENT and order.created_at + PAYMENT_WINDOW <= timezone.now():
        raise IllegalOrderState("订单已过支付期限")

    amount = order.amount_snapshot

    # ---- 3. 幂等：把"判断"交给数据库的唯一索引 ----
    # 注意这里嵌套了一层 atomic：它是 SAVEPOINT。
    # 在 PostgreSQL 中，一个事务里抛出 IntegrityError 会让整个事务进入 aborted 状态，
    # 即使你在 Python 里 catch 住了，后续任何 SQL 都会报
    # "current transaction is aborted"。所以必须用 savepoint 把它隔离，
    # 回滚到 savepoint 之后外层事务还能继续用。
    try:
        with transaction.atomic():
            PaymentCallback.objects.create(
                idempotency_key=nonce,
                order=order,
                payload=payload,
            )
    except IntegrityError:
        # 唯一索引拒绝了这次插入 —— 这个 nonce 已经处理过。
        # 但要区分两种情况：同一订单的重复投递，和不同订单冒用了同一个 nonce。
        existing = PaymentCallback.objects.filter(idempotency_key=nonce).first()
        if existing is None:
            # 撞的是别的约束，不是幂等键，说明这是真 bug，别伪装成"重复"糊过去。
            raise
        if existing.order_id != order.id:
            raise NonceConflict(
                f'幂等键 {nonce} 已用于订单 {existing.order_id}，不能再用于 {order.id}'
            )
        # 同一订单、同一 nonce：这才是真正的重复投递，什么都不做。
        return {'status': 'duplicate', 'order_id': str(order.id)}

    # ---- 4. 首次到达：此时才允许推进状态 ----
    # 如果订单已不在待支付（例如已取消、已支付过），这条回调不能生效。
    # 抛出异常让外层事务整体回滚，连上面刚插入的 PaymentCallback 一起撤销——
    # 否则这条无效回调会占住 nonce，网关换个 nonce 重试反而又能打进来。
    if order.status != OrderStatus.PENDING_PAYMENT:
        raise IllegalOrderState(
            f'订单 {order.id} 当前状态为 {order.status}，不能由支付回调推进'
        )

    # ---- 5. 确认支付：只改订单状态，不动任何余额 ----
    # 钱在下单时就已经从买家可用挪进冻结，回调只是确认"这笔支付成功了"。
    # 如果这里再给买家加可用余额，同一笔钱会被计算两次。
    advance_locked(order, OrderStatus.PAID, 'order.paid', source='gateway')

    return {'status': 'processed', 'order_id': str(order.id), 'amount': str(amount)}

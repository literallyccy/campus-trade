"""SEC: T-06 SR-09. 所有订单状态写入均在持有订单行锁时执行。"""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core import audit
from orders.models import Order, OrderStatus


class IllegalTransition(Exception):
    """操作与当前订单状态不符。"""


class NotParticipant(Exception):
    """订单不可操作，不区分不存在和身份不符。"""


ALLOWED_TRANSITIONS = {
    OrderStatus.PENDING_PAYMENT: {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID: {OrderStatus.SHIPPED, OrderStatus.DISPUTED},
    OrderStatus.SHIPPED: {OrderStatus.COMPLETED, OrderStatus.DISPUTED},
    OrderStatus.DISPUTED: {OrderStatus.COMPLETED, OrderStatus.REFUNDED},
    OrderStatus.COMPLETED: set(),
    OrderStatus.REFUNDED: set(),
    OrderStatus.CANCELLED: set(),
}


def can_transition(current, target):
    return target in ALLOWED_TRANSITIONS.get(current, ())


def locked_order(order_id, **scope):
    try:
        return Order.objects.select_for_update().get(pk=order_id, **scope)
    except Order.DoesNotExist:
        raise NotParticipant from None


def advance_locked(order, target, action, *, actor=None, source='user', fields=()):
    """内部函数。调用者负责授权、行锁及同事务内的资金变动。"""
    previous = order.status
    if not can_transition(previous, target):
        raise IllegalTransition('当前订单状态不允许该操作')
    order.status = target
    order.save(update_fields=['status', 'updated_at', *fields])
    audit.order_event(order, action, previous, actor=actor, source=source)
    return order


def _ship_locked(order, tracking_number, actor):
    order.tracking_number = tracking_number
    order.shipped_at = timezone.now()
    return advance_locked(order, OrderStatus.SHIPPED, 'order.ship', actor=actor,
                          fields=('tracking_number', 'shipped_at'))


@transaction.atomic
def ship(order_id, actor, tracking_number):
    order = locked_order(order_id, seller_id=actor.pk)
    if not isinstance(tracking_number, str) or not tracking_number.strip() or len(tracking_number) > 64:
        raise ValueError
    if not tracking_number.isprintable():
        raise ValueError
    return _ship_locked(order, tracking_number.strip(), actor)


@transaction.atomic
def transition(order_id, to_status):
    """仅保留旧版种子与状态机单测的非资金操作，不对外提供任意目标状态接口。"""
    if settings.IS_PRODUCTION:
        raise IllegalTransition('生产环境禁止使用样例订单操作')
    order = locked_order(order_id)
    if to_status == OrderStatus.SHIPPED:
        return _ship_locked(order, '', order.seller_id)
    if to_status == OrderStatus.PAID:
        return advance_locked(order, to_status, 'order.fixture_paid', source='fixture')
    raise IllegalTransition('涉及资金的操作必须通过对应业务服务执行')

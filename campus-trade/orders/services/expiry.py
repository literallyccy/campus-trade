from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import Account
from catalog.models import Product
from orders.models import Order, OrderStatus
from .order_flow import IllegalTransition, advance_locked, locked_order

PAYMENT_WINDOW = timedelta(minutes=15)


def _cancel_locked(order, *, actor=None):
    if order.status != OrderStatus.PENDING_PAYMENT:
        raise IllegalTransition('只允许取消待支付订单')
    if order.product_id:
        Product.objects.filter(pk=order.product_id, status=Product.Status.DELISTED).update(
            status=Product.Status.ON_SALE)
    account = Account.objects.select_for_update().get(user_id=order.buyer_id)
    account.unfreeze(order.amount_snapshot)
    account.save()
    return advance_locked(
        order, OrderStatus.CANCELLED, 'order.cancel' if actor else 'order.expire',
        actor=actor, source='user' if actor else 'scheduler')


@transaction.atomic
def cancel_pending(order_id, actor):
    return _cancel_locked(locked_order(order_id, buyer_id=actor.pk), actor=actor)


@transaction.atomic
def expire_order(order_id):
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    if (not order or order.status != OrderStatus.PENDING_PAYMENT
            or order.created_at + PAYMENT_WINDOW > timezone.now()):
        return False
    _cancel_locked(order)
    return True

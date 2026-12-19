"""SEC: T-07 SR-10, T-13 SR-11. 锁序为订单、争议（如有）、按用户编号排序的账户。"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import Account
from orders.models import OrderStatus
from .order_flow import IllegalTransition, NotParticipant, advance_locked, locked_order

RECEIPT_WINDOW = timedelta(days=7)


def _release_locked(order, action, *, actor=None, source='user'):
    if order.buyer_id == order.seller_id:
        raise IllegalTransition('交易双方不能相同')
    Account.objects.get_or_create(user_id=order.seller_id)
    accounts = {
        a.user_id: a for a in Account.objects.select_for_update()
        .filter(user_id__in=[order.buyer_id, order.seller_id]).order_by('user_id')
    }
    if order.buyer_id not in accounts:
        raise Account.DoesNotExist('买家账户缺失')
    buyer = accounts[order.buyer_id]
    seller = accounts[order.seller_id]
    if seller.total + order.amount_snapshot >= 10**10:
        raise IllegalTransition('卖家账户已达余额上限，请核对账户')
    buyer.settle_out(order.amount_snapshot)
    seller.receive(order.amount_snapshot)
    buyer.save()
    seller.save()
    return advance_locked(order, OrderStatus.COMPLETED, action, actor=actor, source=source)


@transaction.atomic
def settle(order_id, actor):
    order = locked_order(order_id, buyer_id=actor.pk)
    if order.status != OrderStatus.SHIPPED:
        raise IllegalTransition('仅可确认已发货的订单')
    return _release_locked(order, 'order.confirm', actor=actor)


@transaction.atomic
def auto_confirm(order_id):
    order = locked_order(order_id)
    if (order.status != OrderStatus.SHIPPED or not order.shipped_at
            or order.shipped_at + RECEIPT_WINDOW > timezone.now()):
        return False
    _release_locked(order, 'order.auto_confirm', source='scheduler')
    return True

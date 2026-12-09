"""确认收货与结算（A5 / SR-10 / T-07）。

一次确认收货，要做三件事，且必须同生共死：

    1. 订单状态  shipped -> completed
    2. 买家账户  冻结 -金额，总额 -金额
    3. 卖家账户  可用 +金额，总额 +金额

任何一步单独成功，账就错了。所以整个函数包在一个事务里。
"""
from django.db import transaction

from accounts.models import Account
from orders.models import Order, OrderStatus


class NotParticipant(Exception):
    """调用者不是这笔订单的买家，上层映射为 403。"""


class IllegalTransition(Exception):
    """订单当前状态不允许确认收货，上层映射为 409。"""


@transaction.atomic
def settle(order_id, actor) -> Order:
    """把已发货订单结算给卖家。

    加锁顺序固定为：订单行 -> 买家和卖家账户（按 user_id 升序）。
    顺序固定是为了避免两个方向相反的结算互相等待造成死锁——
    如果 A 结算 B 的订单、B 同时结算 A 的订单，不排序就会锁死。
    """
    try:
        order = Order.objects.select_for_update().get(id=order_id)
    except Order.DoesNotExist:
        raise NotParticipant(f'订单不存在：{order_id}')

    # 只有买家本人能确认收货。卖家、路人都不行。
    if order.buyer_id != actor.pk:
        raise NotParticipant('只有买家可以确认收货')

    if order.status != OrderStatus.SHIPPED:
        raise IllegalTransition(
            f'订单 {order.id} 当前是 {order.status}，不能确认收货'
        )

    amount = order.amount_snapshot

    # 样例商品及普通卖家可能尚未开户；在同一结算事务内建立零余额账户。
    Account.objects.get_or_create(user_id=order.seller_id)
    account_ids = sorted([order.buyer_id, order.seller_id])
    locked = {
        account.user_id: account
        for account in Account.objects.select_for_update()
        .filter(user_id__in=account_ids)
        .order_by('user_id')
    }

    buyer_account = locked[order.buyer_id]
    seller_account = locked[order.seller_id]

    # 买家：冻结与总额同时减少（钱离开这个账户）
    buyer_account.settle_out(amount)
    # 卖家：可用与总额同时增加（钱进入这个账户）
    seller_account.receive(amount)

    buyer_account.save()
    seller_account.save()

    order.status = OrderStatus.COMPLETED
    order.save(update_fields=['status', 'updated_at'])

    return order

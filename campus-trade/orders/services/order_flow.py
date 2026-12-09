"""订单状态机（A2-4 / SR-09 / T-06）。

所有状态变更都必须经过这里。为什么不能散成 if-else：

    散落写法：每个视图里各写一段 `if order.status == 'shipped': ...`，
    加一个新状态就要改十几个地方，漏掉一处就是一个能跳过发货直接确认收货的洞。
    而老师答辩时一定会问："如果我从已退款订单上再确认收货，你怎么拦？"
    如果答案是"看代码"，那就输了；如果答案是"转移表里没有这条边"，就赢了。
"""
from django.db import transaction

from orders.models import Order, OrderStatus


class IllegalTransition(Exception):
    """非法状态迁移，上层映射为 HTTP 409。"""


# 一张表说清所有合法迁移。
# 读法：键是当前状态，值是"允许去往的状态集合"。
# 不在这张表里的边，一律非法——包括看起来无害的重复操作。
ALLOWED_TRANSITIONS = {
    OrderStatus.PENDING_PAYMENT: {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID: {OrderStatus.SHIPPED, OrderStatus.REFUNDED, OrderStatus.DISPUTED},
    OrderStatus.SHIPPED: {OrderStatus.COMPLETED, OrderStatus.DISPUTED},
    # 争议中只能二选一：裁决放款，或裁决退款。不能回到已发货继续走正常流程。
    OrderStatus.DISPUTED: {OrderStatus.COMPLETED, OrderStatus.REFUNDED},
    # 终态：不再有任何出口
    OrderStatus.COMPLETED: set(),
    OrderStatus.REFUNDED: set(),
    OrderStatus.CANCELLED: set(),
}


def can_transition(current: str, to_status: str) -> bool:
    return to_status in ALLOWED_TRANSITIONS.get(current, set())


@transaction.atomic
def transition(order_id, to_status: str) -> Order:
    """把订单迁移到目标状态，非法则抛 IllegalTransition。

    为什么这里要加 select_for_update：
        状态机的判断依赖"当前是什么状态"，而两次并发请求可能同时读到同一个旧状态，
        所以必须先锁行再判断。锁和判断必须在同一个事务里，否则锁了也白锁。
    """
    order = Order.objects.select_for_update().get(id=order_id)

    if not can_transition(order.status, to_status):
        raise IllegalTransition(
            f'订单 {order.id} 不能从 {order.status} 迁移到 {to_status}'
        )

    order.status = to_status
    order.save(update_fields=['status', 'updated_at'])
    return order

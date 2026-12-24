from django.db import connection

from .models import AuditEvent


def record(action, target, *, actor=None, source='user', before='', after='', amount=None):
    """与业务操作同事务。目标使用类型和主键，禁止传递原始请求、口令或会话。"""
    if not connection.in_atomic_block:
        raise RuntimeError('审计必须与业务处于同一事务')
    from accounts.ledger import record_event
    from core.inbox import deliver

    event = AuditEvent.objects.create(
        action=action, target=target, actor_id=getattr(actor, 'pk', actor),
        source=source, before=before, after=after, amount=amount,
    )
    record_event(event)
    deliver(event)
    return event


def order_event(order, action, before='', *, actor=None, source='user'):
    return record(action, f'order:{order.pk}', actor=actor, source=source,
                  before=before, after=order.status, amount=order.amount_snapshot)

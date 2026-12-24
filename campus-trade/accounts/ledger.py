"""账户流水。业务服务锁定账户并保存余额后，在同一事务中调用 record_event。"""
from decimal import Decimal

from django.db import models


class LedgerEntry(models.Model):
    class Kind(models.TextChoices):
        OPENING = 'opening', '期初余额'
        TOPUP = 'topup', '充值到账'
        FREEZE = 'freeze', '下单冻结'
        CANCEL = 'cancel', '取消解冻'
        EXPIRE = 'expire', '超时解冻'
        REFUND = 'refund', '仲裁退款'
        PAYMENT = 'payment', '货款支出'
        INCOME = 'income', '卖出收款'
        RESET = 'reset', '余额调整'

    # 与审计日志一致，保留原始标识，清理演示订单或用户时不改写历史。
    owner_id = models.PositiveBigIntegerField()
    reference = models.UUIDField(null=True)
    event = models.ForeignKey('core.AuditEvent', null=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    occurred_at = models.DateTimeField()
    available_delta = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    frozen_delta = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_delta = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    available_after = models.DecimalField(max_digits=12, decimal_places=2)
    frozen_after = models.DecimalField(max_digits=12, decimal_places=2)
    total_after = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ('-id',)
        default_permissions = ('view',)
        indexes = [models.Index(fields=['owner_id', '-id'], name='ledger_owner_latest')]
        constraints = [
            models.UniqueConstraint(fields=['owner_id', 'event'], name='ledger_owner_event'),
            models.UniqueConstraint(fields=['owner_id', 'reference', 'kind'], name='ledger_owner_ref_kind'),
            models.UniqueConstraint(fields=['owner_id'], condition=models.Q(kind='opening'),
                                    name='ledger_one_opening'),
            models.CheckConstraint(condition=(
                models.Q(available_after__gte=0, frozen_after__gte=0)
                & models.Q(total_after=models.F('available_after') + models.F('frozen_after'))
                & models.Q(total_delta=models.F('available_delta') + models.F('frozen_delta'))
            ), name='ledger_balanced'),
            models.CheckConstraint(condition=(
                models.Q(kind='opening', reference__isnull=True, event__isnull=True,
                         available_delta=0, frozen_delta=0)
                | (models.Q(event__isnull=False) & ~models.Q(kind='opening'))
            ), name='ledger_event_or_opening'),
        ]


Kind = LedgerEntry.Kind
_UNFREEZE = {
    'order.cancel': Kind.CANCEL,
    'order.expire': Kind.EXPIRE,
    'dispute.refund': Kind.REFUND,
}
_RELEASE = {'order.confirm', 'order.auto_confirm', 'dispute.release'}


def _append(event, owner_id, kind, available, frozen, reference=None):
    from .models import Account, InvariantViolation

    # 账户锁由业务层持有，故同一用户的下一笔交易只能在本次提交后记账。
    account = Account.objects.get(user_id=owner_id)
    before = (account.available - available, account.frozen - frozen)
    previous = LedgerEntry.objects.filter(owner_id=owner_id).values_list(
        'available_after', 'frozen_after').first()
    if min(before) < 0 or (previous is not None and before != previous):
        raise InvariantViolation('账户余额与资金流水不一致，已取消交易')

    if previous is None and any(before):
        # 新导入的非零账户只有初始余额，不能把它当成本次充值。
        LedgerEntry.objects.create(
            owner_id=owner_id, kind=Kind.OPENING, occurred_at=event.occurred_at,
            available_after=before[0], frozen_after=before[1], total_after=sum(before),
        )
    LedgerEntry.objects.create(
        owner_id=owner_id, reference=reference, kind=kind, event=event,
        occurred_at=event.occurred_at, available_delta=available, frozen_delta=frozen,
        total_delta=available + frozen, available_after=account.available,
        frozen_after=account.frozen, total_after=account.total,
    )


def record_event(event):
    """以订单或充值单的归属记账。付款回调、发货和投票本身均不划款。"""
    from orders.models import Order, TopUp
    from .models import InvariantViolation

    action = event.action
    if action == 'account.reset':
        _append(event, int(event.target.removeprefix('user:')), Kind.RESET, event.amount, 0)
        return
    if action == 'topup.credit':
        row = TopUp.objects.get(pk=event.target.removeprefix('topup:'))
        if not row.credited_at or row.amount != event.amount:
            raise InvariantViolation('充值单与流水不一致')
        _append(event, row.owner_id, Kind.TOPUP, row.amount, 0, row.pk)
        return
    if action != 'order.create' and action not in _UNFREEZE and action not in _RELEASE:
        return

    order = Order.objects.only('buyer_id', 'seller_id', 'amount_snapshot').get(
        pk=event.target.removeprefix('order:'))
    amount = order.amount_snapshot
    if amount != Decimal(str(event.amount)):
        raise InvariantViolation('订单金额与流水不一致')
    if action == 'order.create':
        _append(event, order.buyer_id, Kind.FREEZE, -amount, amount, order.pk)
    elif action in _UNFREEZE:
        _append(event, order.buyer_id, _UNFREEZE[action], amount, -amount, order.pk)
    else:
        _append(event, order.buyer_id, Kind.PAYMENT, 0, -amount, order.pk)
        _append(event, order.seller_id, Kind.INCOME, amount, 0, order.pk)

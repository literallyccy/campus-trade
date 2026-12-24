"""账户模型：资金托管的基础。

设计要点（对应 A2-5 / SR-11）：
    不变式  available + frozen == total
三笔钱的含义：
    available  买家此刻真能拿来下单的钱
    frozen     已经下过单、被平台托管住、还没放款给卖家的钱
    total      这个人在平台上的总资产（对账用，应当永远等于前两者之和）
"""
from decimal import Decimal

from django.conf import settings
from django.db import models


class InsufficientBalance(Exception):
    """可用余额不足，或变更后出现负数。"""


class InvariantViolation(Exception):
    """余额不变式被破坏：available + frozen != total。"""


class Account(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='account',
        verbose_name='用户',
    )
    available = models.DecimalField('可用余额', max_digits=12, decimal_places=2, default=Decimal('0.00'))
    frozen = models.DecimalField('冻结余额', max_digits=12, decimal_places=2, default=Decimal('0.00'))
    total = models.DecimalField('总资产', max_digits=12, decimal_places=2, default=Decimal('0.00'))
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(
                models.Q(available__gte=0, frozen__gte=0) &
                models.Q(total=models.F('available') + models.F('frozen'))
            ), name='account_nonnegative_and_balanced'),
        ]
        verbose_name = '账户'
        verbose_name_plural = '账户'

    def __str__(self):
        return f'{self.user} 可用={self.available} 冻结={self.frozen} 总额={self.total}'

    # ------------------------------------------------------------------
    # 余额变更：唯一入口
    # ------------------------------------------------------------------
    def move(self, *, available=Decimal('0'), frozen=Decimal('0'), total=Decimal('0')):
        """按增量变更余额，并在写库前校验不变式。

        所有改钱的地方都必须走这里，不要在外面直接 `account.available -= x`。
        原因：散落各处的赋值没法统一校验，一旦某处漏了校验，
        不动式被破坏也不会有人发现，直到对账时才发现差钱。

        注意：本方法**不负责**开事务和加行锁，那是调用方（settlement / order_flow）的事。
        典型的并发写法见 orders/services/settlement.py。
        """
        self.available += Decimal(available)
        self.frozen += Decimal(frozen)
        self.total += Decimal(total)

        if self.available < 0:
            raise InsufficientBalance(f'可用余额不足：{self.available}')
        if self.frozen < 0:
            raise InsufficientBalance(f'冻结余额为负：{self.frozen}')

        self.check_invariant()

    def check_invariant(self):
        """available + frozen 必须恒等于 total，否则整个账户模型就失去了对账意义。"""
        if self.available + self.frozen != self.total:
            raise InvariantViolation(
                f'余额不变式被破坏：{self.available} + {self.frozen} != {self.total}'
            )

    # ------------------------------------------------------------------
    # 三种典型动作，给业务层直接调用
    # ------------------------------------------------------------------
    def freeze(self, amount):
        """下单：可用 -> 冻结，总额不变。"""
        self.move(available=-amount, frozen=amount)

    def unfreeze(self, amount):
        """取消订单 / 超时释放：冻结 -> 可用，总额不变。"""
        self.move(available=amount, frozen=-amount)

    def deposit(self, amount):
        """充值：可用与总额同时增加。"""
        self.move(available=amount, total=amount)

    def settle_out(self, amount):
        """放款给卖家：冻结减少，总额减少（钱离开这个账户）。"""
        self.move(frozen=-amount, total=-amount)

    def receive(self, amount):
        """收款：可用与总额同时增加。"""
        self.move(available=amount, total=amount)


class LoginFailures(models.Model):
    identity = models.CharField(max_length=64, primary_key=True)
    failures = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True)


class Division(models.Model):
    """同名学院可以存在于不同校区，成员归属随学院改名保持不变。"""
    campus = models.CharField(max_length=32)
    name = models.CharField(max_length=32)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['campus', 'name'], name='division_unique_per_campus'),
        ]
        ordering = ('name', 'pk')

    def __str__(self):
        return self.name


class Membership(models.Model):
    """买卖双方由每笔订单确定。校区由受控分配，空值不具有任何辖区权限。"""
    class Role(models.TextChoices):
        MEMBER = 'member', '普通用户'
        ADMIN = 'campus_admin', '校区管理员'
        ARBITRATOR = 'arbitrator', '仲裁员'
        AUDITOR = 'auditor', '审计员'

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='membership')
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    campus = models.CharField(max_length=32, blank=True, db_index=True)
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name='members',
                                 null=True, blank=True)


class LeaveRequest(models.Model):
    """仅在课程保留请假模块时启用，按提交时的校区确定审批范围。"""
    class Status(models.TextChoices):
        PENDING = 'pending', '待审批'
        APPROVED = 'approved', '已同意'
        REJECTED = 'rejected', '已驳回'

    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                  related_name='leave_requests')
    campus = models.CharField(max_length=32)
    start = models.DateField()
    end = models.DateField()
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                 related_name='reviewed_requests', null=True)
    reviewed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(end__gte=models.F('start')), name='leave_valid_dates'),
            models.CheckConstraint(condition=~models.Q(applicant=models.F('reviewer')), name='leave_not_self'),
        ]


from .ledger import LedgerEntry  # noqa: E402, F401

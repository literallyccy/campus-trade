from django.conf import settings
from django.db import models


class AuditEvent(models.Model):
    """SEC: T-11 SR-17. 仅存标识符和业务状态，避免关联删除改写历史。"""
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id = models.PositiveBigIntegerField(null=True)
    source = models.CharField(max_length=20)
    action = models.CharField(max_length=48, db_index=True)
    target = models.CharField(max_length=96, db_index=True)
    before = models.CharField(max_length=96, blank=True)
    after = models.CharField(max_length=96, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True)

    class Meta:
        ordering = ['-id']
        default_permissions = ('view',)


class Notification(models.Model):
    """收件人私有的站内信。正文只描述事件，不复制私密留言、证据或裁决内容。"""
    class Group(models.TextChoices):
        TRADE = 'trade', '交易'
        FUNDS = 'funds', '资金'
        NOTE = 'note', '留言'
        CASE = 'case', '争议'

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='inbox')
    event = models.ForeignKey(AuditEvent, on_delete=models.PROTECT, null=True)
    note = models.OneToOneField('notes.OrderNote', on_delete=models.CASCADE, null=True)
    order_id = models.UUIDField(null=True)
    group = models.CharField(choices=Group.choices, max_length=8)
    title = models.CharField(max_length=64)
    detail = models.CharField(max_length=180)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('-id',)
        default_permissions = ()
        indexes = [
            models.Index(fields=['recipient', '-id'], name='inbox_recipient_latest'),
            models.Index(fields=['recipient', '-id'], condition=models.Q(read_at__isnull=True),
                         name='inbox_unread'),
        ]
        constraints = [
            models.UniqueConstraint(fields=['recipient', 'event'], name='inbox_event_recipient'),
            models.CheckConstraint(condition=(
                models.Q(event__isnull=False, note__isnull=True)
                | models.Q(event__isnull=True, note__isnull=False, order_id__isnull=False)
            ), name='inbox_one_source'),
        ]

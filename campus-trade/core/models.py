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

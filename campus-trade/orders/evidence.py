"""争议举证只在受控视图中读取。附件随业务事务写入，绝不保存到公开 MEDIA_ROOT。"""
from uuid import uuid4

from django.conf import settings
from django.db import models


class Evidence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    dispute = models.ForeignKey('orders.Dispute', on_delete=models.PROTECT, related_name='evidence')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    review_round = models.PositiveIntegerField()
    body = models.CharField(max_length=1000)
    photo = models.BinaryField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']

"""订单留言（FR-14）。

买卖双方在订单下留下的沟通记录：只追加，不提供修改与删除；
只有订单的买卖双方可以查看与留言（SEC: T-05 SR-03），与订单详情接口采用同一判定。
"""
from django.conf import settings
from django.core.validators import MaxLengthValidator
from django.db import models

BODY_MAX_LENGTH = 1000


class OrderNote(models.Model):
    order = models.ForeignKey(
        "orders.Order", on_delete=models.PROTECT, related_name="notes", verbose_name="订单"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="order_notes",
        verbose_name="作者",
    )
    # 内容按原文保存，渲染时由模板自动转义（SEC: T-04 SR-14）。
    body = models.TextField("内容", validators=[MaxLengthValidator(BODY_MAX_LENGTH)])
    created_at = models.DateTimeField("留言时间", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "订单留言"
        verbose_name_plural = "订单留言"
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(check=~models.Q(body=""), name="order_note_body_not_empty"),
        ]

    def __str__(self) -> str:
        return f"订单 {str(self.order_id)[:8]} 的留言 {self.pk}"

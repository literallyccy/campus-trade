"""平台公告（FR-13）。

可见范围：
    - 全平台公告（campus 为空）对所有人可见，包括未登录访问者；
    - 校区公告只对本校区成员与该校区管理员可见；
    - 已撤回的公告对普通访问者不可见。
权限（SEC: T-12 SR-04）：发布、撤回、恢复只允许有所属校区的校区管理员，
校区与作者一律由服务端根据登录用户的 Membership 写入，不采信请求体。
"""
from django.conf import settings
from django.core.validators import MaxLengthValidator
from django.db import models


class Notice(models.Model):
    class Status(models.TextChoices):
        PUBLISHED = "published", "已发布"
        WITHDRAWN = "withdrawn", "已撤回"

    title = models.CharField("标题", max_length=120)
    # 正文按原文保存，渲染时由模板自动转义（SEC: T-04 SR-14）。
    body = models.TextField("正文", validators=[MaxLengthValidator(4000)])
    # 空字符串表示全平台公告；否则为该校区可见。
    campus = models.CharField("校区", max_length=32, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="notices",
        verbose_name="发布人",
    )
    status = models.CharField(
        "状态", max_length=12, choices=Status.choices, default=Status.PUBLISHED, db_index=True
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "公告"
        verbose_name_plural = "公告"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                check=~models.Q(title="") & ~models.Q(body=""), name="notice_title_body_not_empty"
            ),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_platform_wide(self) -> bool:
        return self.campus == ""

from django.contrib.auth import get_user_model
from django.db import transaction

from core import audit
from core.http import forbidden
from .models import Membership

Role = Membership.Role


def has_role(user, role):
    return bool(user.is_authenticated and user.is_active and
                Membership.objects.filter(user_id=user.pk, role=role).exists())


def manages(user, campus):
    """SEC: T-12 SR-04. campus 必须来自受管对象的数据库记录。"""
    return bool(campus and user.is_authenticated and user.is_active and
                Membership.objects.filter(user=user, role=Role.ADMIN, campus=campus).exists())


@transaction.atomic
def assign(actor, user_id, role, campus):
    if not actor.is_superuser or not actor.is_active or actor.pk == user_id:
        raise PermissionError
    if not 0 < user_id < 2**63:
        raise PermissionError
    if role not in Role.values or not isinstance(campus, str) or len(campus) > 32:
        raise ValueError
    campus = campus.strip()
    if (not campus and role == Role.ADMIN) or not campus.isprintable():
        raise ValueError
    target = get_user_model().objects.select_for_update().filter(
        pk=user_id, is_staff=False, is_superuser=False, is_active=True,
    ).first()
    if not target:
        raise PermissionError
    member, _ = Membership.objects.select_for_update().get_or_create(user=target)
    before = f'{member.role}/{member.campus}'
    if member.campus != campus or role != Role.MEMBER:
        member.division = None
    member.role, member.campus = role, campus
    member.save()
    # 已下单商品保留成交时的分区，未成交商品随卖家的校区更新。
    from catalog.models import Product
    Product.objects.filter(seller=target, status__in=[
        Product.Status.ON_SALE, Product.Status.WITHDRAWN
    ]).exclude(campus=campus).update(campus=campus)
    audit.record('role.change', f'user:{target.pk}', actor=actor, before=before,
                 after=f'{role}/{campus}')
    return member


class ReadOnlyAuditorMiddleware:
    """审计员只读。保留本人的会话、改密操作及独立验签的网关回调。"""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return None
        if request.resolver_match.view_name in {
            'inbox:open', 'inbox:read-all',
            'accounts:logout', 'accounts:password_change',
            'orders:payment_callback', 'orders:topup_callback',
        }:
            return None
        if has_role(request.user, Role.AUDITOR):
            return forbidden()
        return None

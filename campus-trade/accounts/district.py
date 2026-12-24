"""辖区成员维护。平台管理员负责划定校区；学院归属不改变角色和校区。"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core import audit
from .models import Division, Membership


def scope(request, *, lock=False):
    managers = Membership.objects.filter(user=request.user, role=Membership.Role.ADMIN)
    if lock:
        managers = managers.select_for_update()
    member = managers.first()
    if not member or not member.campus:
        raise PermissionDenied
    return member.campus


def members(campus):
    return Membership.objects.filter(
        campus=campus, role=Membership.Role.MEMBER, user__is_active=True,
        user__is_superuser=False, user__is_staff=False,
    )


def checked_pk(value):
    text = str(value)
    if not text.isascii() or not text.isdigit() or len(text) > 19 or not 0 < int(text) < 2**63:
        raise PermissionDenied
    return int(text)


def local_division(campus, pk):
    row = Division.objects.select_for_update().filter(campus=campus, pk=checked_pk(pk)).first()
    if row is None:
        raise PermissionDenied
    return row


@never_cache
@login_required
@require_GET
def index(request):
    campus = scope(request)
    rows = members(campus).select_related('user', 'division').order_by('user__username')
    query = request.GET.get('q', '').strip()[:150].replace('\x00', '')
    if query:
        rows = rows.filter(user__username__icontains=query)
    selected = request.GET.get('division', '')
    if selected == 'none':
        rows = rows.filter(division=None)
    elif selected:
        rows = rows.filter(division__campus=campus, division_id=checked_pk(selected))
    return render(request, 'district/index.html', {
        'campus': campus, 'query': query, 'selected': selected,
        'divisions': Division.objects.filter(campus=campus).annotate(size=Count('members')),
        'page_obj': Paginator(rows, 20).get_page(request.GET.get('page')),
    })


@login_required
@require_POST
@transaction.atomic
def division(request, pk=None):
    campus = scope(request, lock=True)
    row = local_division(campus, pk) if pk is not None else Division(campus=campus)
    before = row.name
    if pk is not None and request.POST.get('operation') == 'remove':
        if row.members.exists():
            messages.error(request, '请先调整该学院的成员归属。')
        else:
            row.delete()
            audit.record('division.remove', f'division:{pk}', actor=request.user, before=before)
            messages.success(request, '已移除空学院。')
        return redirect('district:index')
    name = request.POST.get('name', '').strip()
    if not name or len(name) > 32 or not name.isprintable():
        messages.error(request, '请填写 1 至 32 个可见字符。')
        return redirect('district:index')
    row.name = name
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        if not Division.objects.filter(campus=campus, name=name).exists():
            raise
        messages.error(request, '本校区已有同名学院。')
    else:
        audit.record('division.rename' if pk else 'division.create', f'division:{row.pk}',
                     actor=request.user, before=before, after=name)
        messages.success(request, '学院名称已保存。')
    return redirect('district:index')


@login_required
@require_POST
@transaction.atomic
def place(request, pk):
    campus = scope(request, lock=True)
    value = request.POST.get('division')
    target = None if value == '' else local_division(campus, value)
    member = members(campus).select_for_update(of=('self',)).filter(pk=checked_pk(pk)).first()
    if not member:
        raise PermissionDenied
    before = member.division_id
    if before != (target.pk if target else None):
        member.division = target
        member.save(update_fields=['division'])
        audit.record('division.assign', f'user:{member.user_id}', actor=request.user,
                     before=str(before or ''), after=str(member.division_id or ''))
    messages.success(request, '已保存成员的学院归属。')
    return redirect('district:index')

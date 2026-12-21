from django.contrib.auth import get_user_model, logout
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core import audit
from core.http import api, forbidden
from core.models import AuditEvent
from .access import Role, assign, has_role
from .models import Account, Membership


def invalid(form):
    return JsonResponse({'error': 'invalid_fields', 'fields': form.errors.get_json_data()}, status=400)


@require_POST
def register(request):
    if request.user.is_authenticated:
        return forbidden()
    # 只接受表单字段。身份与辖区绝不从注册请求分配。
    form = UserCreationForm(request.POST)
    if not form.is_valid():
        return invalid(form)
    try:
        with transaction.atomic():
            user = form.save()
            Account.objects.create(user=user)
            Membership.objects.create(user=user)
            audit.record('account.register', f'user:{user.pk}', actor=user)
    except IntegrityError:
        if get_user_model().objects.filter(username=form.cleaned_data['username']).exists():
            return JsonResponse({'error': 'username_taken'}, status=409)
        raise
    return JsonResponse({'id': user.pk, 'username': user.username}, status=201)


@require_POST
@api
@transaction.atomic
def password_change(request):
    # SEC: T-10 SR-02. 锁住账户后验证原密码，改密后强制重新登录。
    user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
    form = PasswordChangeForm(user, request.POST)
    if not form.is_valid():
        return invalid(form)
    form.save()
    audit.record('account.password_changed', f'user:{user.pk}', actor=user)
    logout(request)
    return JsonResponse({'status': 'login_required'})


@require_POST
@api
def set_role(request, user_id):
    try:
        member = assign(request.user, user_id, request.data.get('role'), request.data.get('campus', ''))
    except ValueError:
        return JsonResponse({'error': 'invalid_assignment'}, status=400)
    except PermissionError:
        return forbidden()
    return JsonResponse({'user_id': user_id, 'role': member.role, 'campus': member.campus})


@never_cache
@require_GET
@api
def profile(request):
    member = Membership.objects.filter(user=request.user).first()
    account = Account.objects.filter(user=request.user).first()
    return JsonResponse({
        'id': request.user.pk, 'username': request.user.username,
        'role': member.role if member else Role.MEMBER,
        'campus': member.campus if member else '',
        **{k: str(getattr(account, k, '0.00')) for k in ('available', 'frozen', 'total')},
    })


@never_cache
@require_GET
@api
def events(request):
    if not has_role(request.user, Role.AUDITOR):
        return forbidden()
    qs = AuditEvent.objects.all()
    for key in ('action', 'target'):
        if request.GET.get(key):
            value = request.GET[key]
            if not value.isprintable() or len(value) > 96:
                return JsonResponse({'error': 'invalid_filter'}, status=400)
            qs = qs.filter(**{key: value})
    if 'before_id' in request.GET:
        try:
            cursor = int(request.GET['before_id'])
            if not 0 < cursor < 2**63:
                raise ValueError
        except ValueError:
            return JsonResponse({'error': 'invalid_cursor'}, status=400)
        qs = qs.filter(id__lt=cursor)
    return JsonResponse({'events': list(qs.values()[:100])})

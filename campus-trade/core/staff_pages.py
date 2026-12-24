"""权限与争议队列、审计接口保持一致。交易变动只经领域服务执行。"""
from uuid import UUID

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Exists, F, OuterRef, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from accounts.access import Role, has_role
from orders.evidence_views import materials
from orders.models import Dispute, Vote
from orders.services import disputes as reviews
from orders.services.order_flow import IllegalTransition, NotParticipant, locked_order

from .models import AuditEvent


def _queue(user):
    if has_role(user, Role.ARBITRATOR):
        manual = False
    elif user.is_active and user.is_superuser and not has_role(user, Role.AUDITOR):
        manual = True
    else:
        raise PermissionDenied
    cases = Dispute.objects.filter(
        status=Dispute.Status.MANUAL if manual else Dispute.Status.OPEN
    ).exclude(Q(order__buyer=user) | Q(order__seller=user))
    current = Vote.objects.filter(
        dispute_id=OuterRef('pk'), review_round=OuterRef('review_round'), arbitrator=user,
    )
    # 仅展示本轮票数及本人的投票状态，避免泄露他人意见。
    return manual, cases.select_related('order').annotate(
        voted=Exists(current),
        vote_count=Count('votes', filter=Q(votes__review_round=F('review_round'))),
    )


@never_cache
@login_required
@require_GET
def disputes(request):
    manual, cases = _queue(request.user)
    page = Paginator(cases.order_by('voted', 'deadline', 'pk'), 20).get_page(request.GET.get('page'))
    return render(request, 'staff/queue.html', {
        'manual': manual, 'page': page, 'now': timezone.now(),
    })


class ReviewForm(forms.Form):
    review_round = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    evidence_count = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    reason = forms.CharField(label='裁决理由', max_length=500, widget=forms.Textarea(
        attrs={'rows': 4, 'placeholder': '说明你依据的材料和判断。裁决后向双方展示。'}))
    decision = forms.ChoiceField(
        label='裁决意见', choices=[('', '请选择'), ('refund', '退款给买家'), ('release', '放款给卖家')],
    )
    confirm = forms.BooleanField(label='我已核对争议内容及金额，确认提交本轮意见')

    def __init__(self, *args, manual, **kwargs):
        super().__init__(*args, **kwargs)
        if manual:
            self.fields.pop('decision')
            self.fields.pop('reason')
            self.fields.pop('evidence_count')
            self.fields['confirm'].label = '我已核对争议内容，确认重新开启 24 小时复核'

    def clean_reason(self):
        try:
            return reviews.clean_explanation(self.cleaned_data['reason'])
        except ValueError as exc:
            raise forms.ValidationError('请输入有效理由，避免使用不可见字符。') from exc


def _submit(user, case, manual, data):
    if data['review_round'] != case.review_round:
        raise IllegalTransition
    if manual:
        # 锁的顺序与领域服务一致。拒绝重放上一次转人工时的旧表单。
        locked_order(case.order_id)
        if not Dispute.objects.filter(pk=case.pk, review_round=case.review_round).exists():
            raise IllegalTransition
        reviews.reopen(case.order_id, user)
        return '已重新开启复核。货款继续冻结，上一轮投票不计入本轮。'
    case, accepted = reviews.vote(case.order_id, user, data['decision'], data['review_round'],
                                  data['reason'], data['evidence_count'])
    if not accepted:
        return '复核期已过，案件已转人工处理。'
    if case.status == Dispute.Status.MANUAL:
        return '本轮未达成有效的一致意见，已转人工处理。货款继续冻结。'
    if case.status == Dispute.Status.RESOLVED:
        return '两票一致，已退款给买家。' if data['decision'] == Vote.Decision.REFUND else '两票一致，已放款给卖家。'
    return '投票已记录，等待另一位仲裁员复核。'


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def case_detail(request, order_id):
    manual, cases = _queue(request.user)
    case = cases.filter(order_id=order_id).first()
    if not case:
        raise PermissionDenied
    rows = materials(case)
    form = ReviewForm(request.POST if request.method == 'POST' else None,
                      manual=manual, initial={'review_round': case.review_round,
                                              'evidence_count': len(rows)})
    if request.method == 'POST' and form.is_valid():
        if request.POST.get("operation") != ("reopen" if manual else "vote"):
            raise PermissionDenied
        try:
            result = _submit(request.user, case, manual, form.cleaned_data)
        except NotParticipant:
            raise PermissionDenied from None
        except IllegalTransition:
            messages.error(request, '材料或案件状态已更新，请重新进入案件核对。')
        else:
            messages.success(request, result)
        return redirect('staff:disputes')
    return render(request, 'staff/case.html', {
        'case': case, 'materials': rows, 'form': form, 'manual': manual, 'expired': case.deadline <= timezone.now(),
    })


# 记录中保留稳定的操作码。新增业务未配置译名时，仍展示原码。
ACTION_NAMES = {
    'account.register': '注册账户', 'account.password_changed': '修改密码',
    'login.success': '登录成功', 'login.failed': '登录失败', 'login.locked': '登录锁定',
    'logout': '登出', 'role.change': '变更角色或校区',
    'division.create': '新增学院', 'division.rename': '学院改名',
    'division.remove': '删除学院', 'division.assign': '调整学院归属',
    'notice.publish': '发布公告', 'notice.edit': '编辑公告',
    'notice.withdraw': '撤回公告', 'notice.restore': '恢复公告',
    'order.create': '下单冻结', 'order.paid': '支付确认', 'order.ship': '卖家发货',
    'order.cancel': '取消订单', 'order.expire': '超时取消',
    'order.confirm': '确认收货', 'order.auto_confirm': '自动收货',
    'dispute.evidence': '提交举证',
    'dispute.open': '发起争议', 'dispute.vote': '仲裁投票', 'dispute.timeout': '复核超时',
    'dispute.escalate': '转交人工', 'dispute.reopen': '重启复核',
    'dispute.refund': '仲裁退款', 'dispute.release': '仲裁放款',
    'topup.create': '申请充值', 'topup.credit': '充值到账',
    'leave.apply': '提交请假', 'leave.review': '请假审批',
}


class AuditFilter(forms.Form):
    target = forms.CharField(label='订单号或对象标识', max_length=96, required=False,
                             widget=forms.TextInput(attrs={'placeholder': '订单号、user:123 等'}))
    action = forms.CharField(label='操作类型', max_length=48, required=False,
                             widget=forms.TextInput(attrs={'placeholder': '全部操作', 'list': 'actions'}))
    actor_id = forms.IntegerField(label='操作人编号', min_value=1, max_value=2**63 - 1, required=False)

    def clean(self):
        values = super().clean()
        for key in ('target', 'action'):
            if values.get(key) and not values[key].isprintable():
                self.add_error(key, '请输入有效的查询条件。')
        target = values.get('target')
        if target and ':' not in target:
            try:
                values['target'] = f'order:{UUID(target)}'
            except ValueError:
                self.add_error('target', '请输入完整订单号或带类型前缀的对象标识。')
        return values


@never_cache
@login_required
@require_GET
def audit_events(request):
    if not has_role(request.user, Role.AUDITOR):
        raise PermissionDenied
    form = AuditFilter(request.GET)
    events = AuditEvent.objects.none()
    if form.is_valid():
        events = AuditEvent.objects.filter(**{k: v for k, v in form.cleaned_data.items() if v})
    page = Paginator(events, 25).get_page(request.GET.get('page'))
    for event in page:
        event.action_name = ACTION_NAMES.get(event.action, '')
    codes = AuditEvent.objects.order_by('action').values_list('action', flat=True).distinct()
    return render(request, 'staff/audit.html', {
        'form': form,
        'actions': [(code, ACTION_NAMES.get(code, '')) for code in codes],
        'page': page,
    })

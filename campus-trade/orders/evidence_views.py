"""买卖双方共用的举证页。复核人员经工作台查看同一组材料。"""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.db.models.functions import Length
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from accounts.access import Role, has_role
from catalog.forms import ListingPhotoField
from .models import Dispute, Evidence, OrderStatus
from .services import disputes
from .services.order_flow import IllegalTransition, NotParticipant


class EvidenceForm(forms.Form):
    review_round = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    body = forms.CharField(
        label='情况说明', max_length=1000,
        widget=forms.Textarea(attrs={'rows': 5, 'placeholder': '说明发生了什么，以及图片中需要核对的细节。'}),
    )
    photo = ListingPhotoField('照片（选填）')

    def clean_body(self):
        try:
            return disputes.clean_explanation(self.cleaned_data['body'], 1000)
        except ValueError as exc:
            raise forms.ValidationError('请输入有效说明，避免使用不可见字符。') from exc

    def clean_photo(self):
        if len(self.files.getlist('photo')) > 1:
            raise forms.ValidationError('每份材料只能附一张照片。')
        return self.cleaned_data['photo']


def materials(case):
    # 仅查询元数据，图片单独鉴权读取。
    return list(case.evidence.defer('photo').annotate(photo_size=Length('photo')))


def _participant_case(user, order_id):
    case = Dispute.objects.select_related('order').filter(
        Q(order__buyer=user) | Q(order__seller=user), order_id=order_id,
    ).first()
    if not case:
        raise PermissionDenied
    return case


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def case_detail(request, order_id):
    case = _participant_case(request.user, order_id)
    final = case.status == Dispute.Status.RESOLVED
    votes = case.votes.filter(review_round=case.review_round).order_by('created_at', 'id')
    rows = materials(case)
    remaining = disputes.MAX_EVIDENCE_PER_PARTY - sum(
        item.review_round == case.review_round and item.author_id == request.user.pk for item in rows
    )
    accepting = (
        case.status == Dispute.Status.OPEN and case.order.status == OrderStatus.DISPUTED
        and case.deadline > timezone.now() and not votes.exists()
        and not has_role(request.user, Role.AUDITOR)
    )
    can_submit = accepting and remaining > 0
    initial = {'review_round': case.review_round}
    form = EvidenceForm(initial=initial)
    status = 200
    if request.method == 'POST':
        if not can_submit:
            return _conflict(request, order_id)
        form = EvidenceForm(request.POST, request.FILES)
        if form.is_valid():
            fields = form.cleaned_data
            photo = fields['photo']
            try:
                disputes.submit_evidence(order_id, request.user, fields['review_round'],
                                         fields['body'], photo.read() if photo else None)
            except NotParticipant:
                raise PermissionDenied from None
            except IllegalTransition:
                return _conflict(request, order_id)
            messages.success(request, '材料已提交，交易双方和复核人员均可查看。')
            return redirect('evidence:case', order_id=order_id)
        status = 400
    return render(request, 'evidence/case.html', {
        'case': case, 'materials': rows, 'form': form, 'remaining': remaining,
        'quota_reached': accepting and remaining <= 0,
        'can_submit': can_submit, 'decisions': votes if final else (),
    }, status=status)


def _conflict(request, order_id):
    return render(request, 'evidence/closed.html', {'order_id': order_id}, status=409)


@never_cache
@login_required
@require_GET
def image(request, order_id, pk):
    user = request.user
    scope = Q(dispute__order__buyer=user) | Q(dispute__order__seller=user)
    if has_role(user, Role.ARBITRATOR):
        scope |= Q(dispute__status=Dispute.Status.OPEN)
    elif user.is_superuser and user.is_active and not has_role(user, Role.AUDITOR):
        scope |= Q(dispute__status=Dispute.Status.MANUAL)
    photo = Evidence.objects.filter(
        scope, pk=pk, dispute__order_id=order_id, photo__isnull=False,
    ).values_list('photo', flat=True).first()
    if not photo:
        raise PermissionDenied
    response = HttpResponse(bytes(photo), content_type='image/jpeg')
    response['Content-Disposition'] = 'inline; filename="evidence.jpg"'
    response['Cross-Origin-Resource-Policy'] = 'same-origin'
    response['X-Content-Type-Options'] = 'nosniff'
    return response

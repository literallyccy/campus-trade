"""可选课程模块。审批人只读本校区的申请，不能给自己审批。"""
from datetime import date

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from core import audit
from core.http import api, forbidden
from .models import LeaveRequest, Membership


def fields(row):
    return {
        'id': row.pk, 'applicant_id': row.applicant_id, 'campus': row.campus,
        'start': row.start, 'end': row.end, 'reason': row.reason, 'status': row.status,
        'reviewer_id': row.reviewer_id, 'reviewed_at': row.reviewed_at,
    }


@require_http_methods(['GET', 'POST'])
@api
@transaction.atomic
def requests(request):
    user = request.user
    member = Membership.objects.filter(user=user).first()
    if request.method == 'GET':
        if request.GET.get('scope') == 'pending':
            if not member or not member.campus or member.role != Membership.Role.ADMIN:
                return forbidden()
            qs = LeaveRequest.objects.filter(
                campus=member.campus, status=LeaveRequest.Status.PENDING).exclude(applicant=user)
        else:
            qs = LeaveRequest.objects.filter(applicant=user)
        return JsonResponse({'requests': [fields(row) for row in qs.order_by('-id')[:100]]})

    if not member or not member.campus:
        return forbidden()
    reason = request.data.get('reason')
    try:
        start = date.fromisoformat(request.data['start'])
        end = date.fromisoformat(request.data['end'])
        if (end < start or not isinstance(reason, str) or not reason.strip()
                or len(reason) > 300 or '\x00' in reason):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'error': 'invalid_request'}, status=400)
    row = LeaveRequest.objects.create(applicant=user, campus=member.campus,
                                      start=start, end=end, reason=reason.strip())
    audit.record('leave.apply', f'leave:{row.pk}', actor=user, after=row.status)
    return JsonResponse(fields(row), status=201)


@require_POST
@api
@transaction.atomic
def review(request, pk):
    admin = Membership.objects.select_for_update().filter(
        user=request.user, role=Membership.Role.ADMIN).first()
    if not admin or not admin.campus:
        return forbidden()
    row = LeaveRequest.objects.select_for_update().filter(
        pk=pk, campus=admin.campus).exclude(applicant=request.user).first()
    if row is None:
        return forbidden()
    if row.status != LeaveRequest.Status.PENDING:
        return JsonResponse({'error': 'already_reviewed'}, status=409)
    decision = request.data.get('decision')
    if decision not in (LeaveRequest.Status.APPROVED, LeaveRequest.Status.REJECTED):
        return JsonResponse({'error': 'invalid_decision'}, status=400)
    row.status, row.reviewer, row.reviewed_at = decision, request.user, timezone.now()
    row.save(update_fields=['status', 'reviewer', 'reviewed_at'])
    audit.record('leave.review', f'leave:{row.pk}', actor=request.user,
                 before=LeaveRequest.Status.PENDING, after=row.status)
    return JsonResponse(fields(row))

from functools import wraps

from django.db.models import Count, F, Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.access import Role, has_role
from core.http import api, forbidden
from orders.models import Dispute, TopUp
from orders.services import disputes, gateway, payment
from orders.services.expiry import cancel_pending
from orders.services.order_flow import IllegalTransition, NotParticipant, ship


@require_GET
@api
def invalid_order(request, invalid_id):
    return forbidden()


def operation(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except NotParticipant:
            return forbidden()
        except (IllegalTransition, payment.IllegalOrderState):
            return JsonResponse({'error': 'illegal_transition'}, status=409)
        except payment.NonceConflict:
            return JsonResponse({'error': 'nonce_conflict'}, status=409)
        except (payment.CallbackRejected, ValueError):
            return JsonResponse({'error': 'invalid_request'}, status=400)
    return wrapped


@require_POST
@api
@operation
def cancel(request, order_id):
    order = cancel_pending(order_id, request.user)
    return JsonResponse({'id': order.pk, 'status': order.status})


@require_POST
@api
@operation
def ship_order(request, order_id):
    order = ship(order_id, request.user, request.data.get('tracking_number'))
    return JsonResponse({'id': order.pk, 'status': order.status,
                         'tracking_number': order.tracking_number, 'shipped_at': order.shipped_at})


@require_POST
@api
@operation
def demo_pay(request, order_id):
    return JsonResponse(gateway.demo_pay(order_id, request.user))


def describe(case):
    return {
        'order_id': case.order_id, 'order_status': case.order.status,
        'status': case.status, 'reason': case.reason, 'deadline': case.deadline,
        'review_round': case.review_round, 'amount': case.order.amount_snapshot,
        'evidence_count': (case.material_count if hasattr(case, 'material_count')
                           else case.evidence.count()),
        'votes': (case.vote_count if hasattr(case, 'vote_count')
                  else case.votes.filter(review_round=case.review_round).count()),
    }


@require_POST
@api
@operation
def dispute(request, order_id):
    case = disputes.open_dispute(order_id, request.user, request.data.get('reason'))
    return JsonResponse(describe(case), status=201)


@never_cache
@require_GET
@api
def queue(request):
    user = request.user
    qs = Dispute.objects.select_related('order').exclude(
        Q(order__buyer=user) | Q(order__seller=user))
    if has_role(user, Role.ARBITRATOR):
        qs = qs.filter(status=Dispute.Status.OPEN)
    elif user.is_superuser and user.is_active and not has_role(user, Role.AUDITOR):
        qs = qs.filter(status=Dispute.Status.MANUAL)
    else:
        return forbidden()
    if 'after_id' in request.GET:
        try:
            cursor = int(request.GET['after_id'])
            if not 0 <= cursor < 2**63:
                raise ValueError
        except ValueError:
            return JsonResponse({'error': 'invalid_cursor'}, status=400)
        qs = qs.filter(pk__gt=cursor)
    qs = qs.annotate(
        vote_count=Count('votes', distinct=True, filter=Q(votes__review_round=F('review_round'))),
        material_count=Count('evidence', distinct=True),
    )
    return JsonResponse({'cases': [dict(describe(c), id=c.pk) for c in qs.order_by('pk')[:50]]})


@require_POST
@api
@operation
def vote(request, order_id):
    number = request.data.get('review_round')
    if type(number) is not int or number < 1:
        raise ValueError
    case, accepted = disputes.vote(
        order_id, request.user, request.data.get('decision'), number,
        request.data.get('reason'), request.data.get('evidence_count', 0),
    )
    if not accepted:
        return JsonResponse({'error': 'deadline_passed'}, status=409)
    return JsonResponse(describe(case))


@require_POST
@api
@operation
def reopen(request, order_id):
    return JsonResponse(describe(disputes.reopen(order_id, request.user)))


def topup_info(row):
    return {'id': row.pk, 'amount': format(row.amount, '.2f'),
            'status': 'credited' if row.credited_at else 'pending'}


@require_POST
@api
@operation
def topup(request):
    row, created = gateway.request_topup(
        request.user, request.data.get('request_id'), request.data.get('amount'))
    return JsonResponse(topup_info(row), status=201 if created else 200)


@never_cache
@require_GET
@api
def topup_detail(request, topup_id):
    row = TopUp.objects.filter(pk=topup_id, owner=request.user).first()
    return JsonResponse(topup_info(row)) if row else forbidden()


@require_POST
@api
@operation
def demo_credit(request, topup_id):
    return JsonResponse(gateway.demo_credit(topup_id, request.user))


@csrf_exempt  # 独立网关通知，只使用签名认证，不使用会话身份
@require_POST
@operation
def topup_callback(request):
    return JsonResponse(gateway.credit(
        body=request.body.decode('utf-8'), timestamp=request.headers.get('X-Timestamp', ''),
        nonce=request.headers.get('X-Nonce', ''), signature=request.headers.get('X-Signature', '')))

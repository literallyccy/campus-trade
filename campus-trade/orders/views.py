"""订单接口。

对外暴露四类：
    POST /api/orders/                   下单（冻结额度）
    GET  /api/orders/<id>/              订单详情（对象级权限）
    POST /api/orders/<id>/ship/         卖家发货
    POST /api/orders/<id>/confirm/      确认收货（买家本人）
    POST /api/orders/payment/callback/  支付回调（网关，验签 + 幂等）
"""
import json

from django.db.models import Q
from django.views.decorators.cache import never_cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from orders.models import Order
from core.http import forbidden
from orders.services.limits import submission_retry_after
from orders.services.ordering import (
    BalanceTooLow,
    OwnProduct,
    ProductNotFound,
    ProductUnavailable,
    create_order,
)
from orders.services.payment import (
    AmountMismatch,
    IllegalOrderState,
    InvalidCallback,
    NonceConflict,
    OrderNotFound,
    SignatureInvalid,
    TimestampExpired,
    handle_callback,
)
from orders.services.settlement import IllegalTransition, NotParticipant, settle


def _require_login(request):
    """API 未登录返回 401，而不是重定向到登录页。"""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)
    return None


# ---------------------------------------------------------------------------
# 下单：冻结额度（SR-06 / SR-10 / SR-11）
# ---------------------------------------------------------------------------
@require_POST
def order_create(request):
    """按商品挂牌价下单。

    请求体里的 amount 一律忽略——金额只从服务端读到的商品价取（SR-06）。
    引用它只是为了在日志里留下"客户端试图报多少"，不参与任何计算。
    """
    denied = _require_login(request)
    if denied:
        return denied

    retry = submission_retry_after(request.user)
    if retry:
        return JsonResponse({'error': 'rate_limited', 'detail': '下单过于频繁，请稍后重试。'},
                            status=429, headers={'Retry-After': str(retry)})

    try:
        payload = json.loads(request.body or b'{}')
    except (ValueError, RecursionError):
        return JsonResponse({'error': 'invalid_json'}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({'error': 'invalid_request'}, status=400)

    product_id = payload.get('product_id')
    if product_id in (None, ''):
        return JsonResponse({'error': 'invalid_request', 'detail': '缺少 product_id'}, status=400)

    if (type(product_id) not in (str, int) or not str(product_id).isascii()
            or not str(product_id).isdecimal() or len(str(product_id)) > 19
            or not 0 < int(product_id) < 2**63):
        return JsonResponse({'error': 'product_not_found'}, status=404)

    try:
        order = create_order(
            buyer=request.user,
            product_id=product_id,
            claimed_amount=payload.get('amount'),
        )
    except ProductNotFound as exc:
        return JsonResponse({'error': 'product_not_found', 'detail': str(exc)}, status=404)
    except ProductUnavailable as exc:
        return JsonResponse({'error': 'product_unavailable', 'detail': str(exc)}, status=409)
    except OwnProduct:
        return JsonResponse({'error': 'own_product', 'detail': '不能购买自己发布的商品'}, status=403)
    except BalanceTooLow:
        return JsonResponse({'error': 'insufficient_balance', 'detail': '可用余额不足'}, status=400)

    account = request.user.account
    return JsonResponse({
        'id': str(order.id),
        'status': order.status,
        'amount': str(order.amount_snapshot),
        'buyer_available': str(account.available),
        'buyer_frozen': str(account.frozen),
    }, status=201)


# ---------------------------------------------------------------------------
# 订单详情：对象级权限（SR-03 / T-05）
# ---------------------------------------------------------------------------
@never_cache
@require_GET
def order_detail(request, order_id):
    denied = _require_login(request)
    if denied:
        return denied

    # 在查询时限制可见范围，两种不可见情况共用同一条拒绝路径。
    order = Order.objects.select_related('buyer', 'seller', 'dispute').filter(
        Q(buyer=request.user) | Q(seller=request.user), pk=order_id,
    ).first()
    if order is None:
        return JsonResponse({'error': 'forbidden'}, status=403)

    case = getattr(order, 'dispute', None)
    return JsonResponse({
        'id': str(order.id),
        'status': order.status,
        'amount': str(order.amount_snapshot),
        'buyer': order.buyer.get_username(),
        'seller': order.seller.get_username(),
        'created_at': order.created_at.isoformat(),
        'tracking_number': order.tracking_number,
        'shipped_at': order.shipped_at,
        'dispute': case.status if case else None,
        'review_deadline': case.deadline if case else None,
        'review_round': case.review_round if case else None,
    })


# ---------------------------------------------------------------------------
# 确认收货：结算（A5）
# ---------------------------------------------------------------------------
@require_POST
def confirm_order(request, order_id):
    denied = _require_login(request)
    if denied:
        return denied

    try:
        order = settle(order_id, request.user)
    except NotParticipant:
        return forbidden()
    except IllegalTransition as exc:
        return JsonResponse({'error': 'illegal_transition', 'detail': str(exc)}, status=409)

    buyer_account = order.buyer.account
    return JsonResponse({
        'id': str(order.id),
        'status': order.status,
        'buyer_frozen': str(buyer_account.frozen),
    })


# ---------------------------------------------------------------------------
# 支付回调：验签 + 幂等（A2 / A3）
# ---------------------------------------------------------------------------
@csrf_exempt
@require_POST
def payment_callback(request):
    try:
        body = request.body.decode('utf-8')
    except UnicodeDecodeError:
        return JsonResponse({'error': 'invalid_callback'}, status=400)
    timestamp = request.headers.get('X-Timestamp', '')
    nonce = request.headers.get('X-Nonce', '')
    signature = request.headers.get('X-Signature', '')

    try:
        result = handle_callback(
            body=body,
            timestamp=timestamp,
            nonce=nonce,
            signature=signature,
        )
    except InvalidCallback:
        return JsonResponse({'error': 'invalid_callback'}, status=400)
    except TimestampExpired as exc:
        return JsonResponse({'error': 'timestamp_expired', 'detail': str(exc)}, status=400)
    except SignatureInvalid as exc:
        return JsonResponse({'error': 'signature_invalid', 'detail': str(exc)}, status=400)
    except AmountMismatch as exc:
        return JsonResponse({'error': 'amount_mismatch', 'detail': str(exc)}, status=400)
    except OrderNotFound as exc:
        return JsonResponse({'error': 'order_not_found', 'detail': str(exc)}, status=404)
    except NonceConflict as exc:
        # 幂等键被跨订单复用：是冲突，不是重复投递，绝不能回 200。
        return JsonResponse({'error': 'nonce_conflict', 'detail': str(exc)}, status=409)
    except IllegalOrderState as exc:
        # 订单已不在待支付：拒绝，且 handle_callback 的事务已整体回滚。
        return JsonResponse({'error': 'illegal_order_state', 'detail': str(exc)}, status=409)

    return JsonResponse(result, status=200)

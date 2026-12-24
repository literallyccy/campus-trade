"""订单、资金及复核进展的站内通知。所有写入都在业务事务中完成。"""
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Max
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.functional import SimpleLazyObject
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from orders.models import Order, TopUp
from .models import Notification

Group = Notification.Group

# 买方、卖方看到各自的资金方向和可执行动作。仲裁员的选择在裁决之前不外显。
TEXT = {
    'order.create': (Group.TRADE, '订单已创建', '已冻结 ¥{amount}，请在 15 分钟内支付。', '买家已下单，请等待付款。'),
    'order.cancel': (Group.TRADE, '订单已取消', '¥{amount} 已解冻，退回可用余额。', '买家已取消订单，商品已恢复在售。'),
    'order.expire': (Group.TRADE, '支付超时', '订单已自动取消，¥{amount} 已解冻。', '订单已自动取消，商品已恢复在售。'),
    'order.paid': (Group.TRADE, '支付已确认', '货款仍在托管中，等待卖家发货。', '买家已付款，发货后请填写物流单号。'),
    'order.ship': (Group.TRADE, '商品已发货', '请查看物流信息，收到实物后再确认。', '已记录物流单号，等待买家确认收货。'),
    'order.confirm': (Group.FUNDS, '交易完成', '¥{amount} 已支付给卖家。', '买家已确认收货，¥{amount} 已到账。'),
    'order.auto_confirm': (Group.FUNDS, '系统已自动收货', '¥{amount} 已支付给卖家。', '发货已满 7 天，¥{amount} 已到账。'),
    'dispute.open': (Group.CASE, '交易进入争议处理', '货款继续冻结。可在首票提交前补充证据。', None),
    'dispute.evidence': (Group.CASE, '收到新证据', '对方已补充材料，点击查看。', None),
    'dispute.reopen': (Group.CASE, '争议已重新复核', '新一轮复核已开始，可在首票提交前补充证据。', None),
    'dispute.escalate': (Group.CASE, '争议已转人工', '本轮未形成有效裁决，货款继续冻结。', None),
    'dispute.timeout': (Group.CASE, '复核超时', '案件已转交人工处理，货款继续冻结。', None),
    'dispute.release': (Group.CASE, '仲裁结果 · 放款', '¥{amount} 已支付给卖家。可查看裁决理由。', '¥{amount} 已到账。可查看裁决理由。'),
    'dispute.refund': (Group.CASE, '仲裁结果 · 退款', '¥{amount} 已退回可用余额。可查看裁决理由。', '¥{amount} 已退回买家。可查看裁决理由。'),
}


def deliver(event):
    if event.action == 'topup.credit':
        owner = TopUp.objects.values_list('owner_id', flat=True).get(pk=event.target.split(':', 1)[1])
        Notification.objects.create(recipient_id=owner, event=event, group=Group.FUNDS,
                                    title='充值已到账', detail=f'可用余额增加 ¥{event.amount:.2f}。')
    elif event.action in TEXT:
        order = Order.objects.only('buyer_id', 'seller_id', 'amount_snapshot').get(
            pk=event.target.split(':', 1)[1])
        group, title, buyer_text, seller_text = TEXT[event.action]
        people = [(order.buyer_id, buyer_text), (order.seller_id, seller_text or buyer_text)]
        Notification.objects.bulk_create([
            Notification(recipient_id=uid, event=event, order_id=order.pk, group=group,
                         title=title, detail=body.format(amount=f'{order.amount_snapshot:.2f}'))
            for uid, body in people
            if event.action != 'dispute.evidence' or uid != event.actor_id
        ])


def new_note(note):
    other = note.order.seller_id if note.author_id == note.order.buyer_id else note.order.buyer_id
    Notification.objects.create(recipient_id=other, order_id=note.order_id, note=note, group=Group.NOTE,
                                title='新订单留言', detail='交易对方发来一条留言。')


def unread_count(user):
    return Notification.objects.filter(recipient=user, read_at=None).count()


def inbox_context(request):
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return {}
    return {'unread_total': SimpleLazyObject(lambda: unread_count(request.user))}


@never_cache
@require_GET
def count(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)
    return JsonResponse({'unread': unread_count(request.user)})


@never_cache
@login_required
@require_GET
def index(request):
    rows = Notification.objects.filter(recipient=request.user)
    latest = rows.aggregate(n=Max('pk'))['n']
    group = request.GET.get('group')
    if group in Group.values:
        rows = rows.filter(group=group)
    else:
        group = ''
    unread = request.GET.get('unread') == '1'
    if unread:
        rows = rows.filter(read_at=None)
    return render(request, 'inbox.html', {
        'page_obj': Paginator(rows, 16).get_page(request.GET.get('page')),
        'groups': Group.choices, 'selected': group, 'only_unread': unread, 'latest': latest,
    })


@login_required
@require_POST
def read_all(request):
    # 新消息不能被尚未刷新的页面误标为已读。
    try:
        through = int(request.POST.get('through', ''))
        if not 0 < through < 2**63:
            raise ValueError
    except ValueError:
        raise Http404
    Notification.objects.filter(recipient=request.user, read_at=None, pk__lte=through).update(read_at=timezone.now())
    return redirect('inbox:index')


@login_required
@require_POST
def open_message(request, pk):
    if pk >= 2**63:
        raise Http404
    message = get_object_or_404(Notification, recipient=request.user, pk=pk)
    if message.read_at is None:
        Notification.objects.filter(pk=pk, read_at=None).update(read_at=timezone.now())
    if message.order_id is None:
        return redirect('accounts:ledger')
    if message.group == Group.NOTE:
        return redirect('notes:order-notes', message.order_id)
    if message.group == Group.CASE:
        return redirect('evidence:case', message.order_id)
    return redirect('catalog:order-page', message.order_id)

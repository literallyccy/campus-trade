from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from catalog.models import Product
from orders.models import Order, OrderStatus
from .models import Account

FILTERS = {
    "posts": {"": "全部", "live": "在售", "taken": "已下单", "withdrawn": "已撤回"},
    "orders": {"": "全部", "open": "进行中", "completed": "已完成", "closed": "已关闭"},
}
TABS = {"posts": "我的发布", "purchases": "购买记录", "sales": "卖出记录"}


@never_cache
@login_required
@require_safe
def mine(request):
    user = request.user
    tab = request.GET.get("tab", "posts")
    if tab not in TABS:
        tab = "posts"
    choices = FILTERS["posts" if tab == "posts" else "orders"]
    state = request.GET.get("state", "")
    if state not in choices:
        state = ""
    sets = {
        "posts": Product.objects.filter(seller=user),
        "purchases": Order.objects.filter(buyer=user),
        "sales": Order.objects.filter(seller=user),
    }
    rows = sets[tab]
    if tab == "posts":
        current = Order.objects.filter(product_id=OuterRef("pk"), seller=user).exclude(
            status=OrderStatus.CANCELLED
        ).order_by()
        rows = rows.annotate(sale=Subquery(current.values("pk")[:1]))
        if state == "live":
            rows = rows.filter(status=Product.Status.ON_SALE, sale__isnull=True)
        elif state == "withdrawn":
            rows = rows.filter(status=Product.Status.WITHDRAWN)
        elif state == "taken":
            rows = rows.filter(sale__isnull=False)
    else:
        rows = rows.select_related("product", "snapshot", "seller", "buyer")
        closed = [OrderStatus.CANCELLED, OrderStatus.REFUNDED]
        if state == "open":
            rows = rows.exclude(status__in=[*closed, OrderStatus.COMPLETED])
        elif state == "completed":
            rows = rows.filter(status=OrderStatus.COMPLETED)
        elif state == "closed":
            rows = rows.filter(status__in=closed)
    page = Paginator(rows.order_by("-created_at", "-pk"), 12).get_page(request.GET.get("page"))
    tabs = [(key, label, page.paginator.count if key == tab and not state else sets[key].count())
            for key, label in TABS.items()]
    return render(request, "account_market.html", {
        "tabs": tabs, "tab": tab, "filters": choices.items(), "state": state, "page": page,
        "wallet": Account.objects.filter(user=user).first(),
    })


@never_cache
@login_required
@require_POST
@transaction.atomic
def change_listing(request, pk, action):
    transitions = {
        "withdraw": (Product.Status.ON_SALE, Product.Status.WITHDRAWN, "已撤回发布"),
        "restore": (Product.Status.WITHDRAWN, Product.Status.ON_SALE, "已重新发布"),
    }
    if action not in transitions:
        raise Http404
    before, after, notice = transitions[action]
    # 与下单使用同一把商品行锁，获取后重新判断，避免旧页面覆盖成交状态。
    item = Product.objects.select_for_update().filter(pk=pk, seller=request.user).first()
    if not item:
        return HttpResponseForbidden("无法操作这件商品。")
    if item.status != before or item.orders.exclude(status=OrderStatus.CANCELLED).exists():
        return JsonResponse({"detail": "商品状态已变化，请刷新后重试。"}, status=409)
    item.status = after
    item.save(update_fields=["status", "updated_at"])
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"detail": notice})
    messages.success(request, notice)
    return redirect(reverse("accounts:mine") + "?" + urlencode({
        "state": request.POST.get("state", ""), "page": request.POST.get("page", "1")
    }))

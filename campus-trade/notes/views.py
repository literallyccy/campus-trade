from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from orders.models import Order

from .forms import OrderNoteForm
from .models import OrderNote


def load_participant_order(request, order_id):
    """返回当前用户参与的订单。

    SEC: T-05 SR-03 —— 与订单详情接口采用同一判定：只有买家或卖家可以访问，
    其他已登录用户一律 403；订单不存在返回 404。
    """
    order = get_object_or_404(Order.objects.select_related("buyer", "seller"), pk=order_id)
    if request.user.pk not in (order.buyer_id, order.seller_id):
        raise PermissionDenied
    return order


class OrderNotesView(LoginRequiredMixin, View):
    """订单留言页：查看留言列表（GET）与发表留言（POST）。"""

    http_method_names = ["get", "post"]
    template_name = "notes/order_notes.html"

    def get(self, request, order_id):
        order = load_participant_order(request, order_id)
        return render(
            request,
            self.template_name,
            {
                "order": order,
                "notes": order.notes.select_related("author"),
                "form": OrderNoteForm(),
            },
        )

    def post(self, request, order_id):
        order = load_participant_order(request, order_id)
        form = OrderNoteForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                self.template_name,
                {"order": order, "notes": order.notes.select_related("author"), "form": form},
                status=400,
            )
        OrderNote.objects.create(order=order, author=request.user, body=form.cleaned_data["body"])
        messages.success(request, "留言已发表。")
        # 重定向到自身，避免刷新页面时重复提交。
        return redirect("notes:order-notes", order_id=order.pk)

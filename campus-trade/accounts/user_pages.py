"""账户表单及仅本人可见的充值记录、资金流水。"""
from decimal import Decimal
from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from orders.models import TopUp
from orders.services import gateway, payment
from orders.services.order_flow import IllegalTransition, NotParticipant
from .access import Role, has_role
from .models import Account, LedgerEntry


class TopUpForm(forms.Form):
    request_id = forms.UUIDField(initial=uuid4, widget=forms.HiddenInput)
    amount = forms.DecimalField(
        label="充值金额（元）", max_digits=10, decimal_places=2,
        min_value=Decimal("0.01"), max_value=Decimal("99999999.99"),
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "placeholder": "0.00"}),
    )


def can_top_up(user):
    return bool(gateway.demo_enabled() and settings.PAYMENT_GATEWAY_SECRET
                and not has_role(user, Role.AUDITOR))


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def wallet(request):
    enabled = can_top_up(request.user)
    form = TopUpForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not enabled:
            raise PermissionDenied
        if form.is_valid():
            try:
                row, created = gateway.request_topup(
                    request.user, str(form.cleaned_data["request_id"]),
                    format(form.cleaned_data["amount"], ".2f"),
                )
            except IllegalTransition:
                messages.error(request, "这笔充值已提交。如需更改金额，请重新创建充值单。")
            else:
                if created:
                    messages.info(request, f"已创建 ¥{row.amount} 的充值单，请核对金额后确认。")
                else:
                    messages.info(request, "这笔充值已提交，请查看充值记录。")
            return redirect("accounts:wallet")
        if "request_id" in form.errors:
            messages.error(request, "充值单号无效，请重新填写。")
            return redirect("accounts:wallet")

    records = TopUp.objects.filter(owner=request.user).order_by("-created_at", "-pk")
    return render(request, "accounts/wallet.html", {
        "wallet": Account.objects.filter(user=request.user).first(),
        "page": Paginator(records, 12).get_page(request.GET.get("page")),
        "enabled": enabled,
        "form": form,
    })


@never_cache
@login_required
@require_POST
def confirm_credit(request, topup_id):
    if not can_top_up(request.user):
        raise PermissionDenied
    try:
        gateway.demo_credit(topup_id, request.user)
    except NotParticipant:
        raise PermissionDenied
    except payment.NonceConflict:
        # 重新点击确认会生成新的网关通知，不能再次入账。
        messages.info(request, "充值状态已更新，请核对充值记录。")
    except IllegalTransition:
        messages.error(request, "充值后将超过余额上限，未入账。")
    else:
        messages.success(request, "充值已到账。")
    return redirect("accounts:wallet")


class LedgerFilter(forms.Form):
    kind = forms.ChoiceField(
        label="资金类型", required=False,
        choices=[("", "全部类型"), *LedgerEntry.Kind.choices],
    )
    reference = forms.UUIDField(
        label="订单号或充值单号", required=False,
        widget=forms.TextInput(attrs={"placeholder": "输入完整单号", "maxlength": "36"}),
        error_messages={"invalid": "请填写完整的订单号或充值单号。"},
    )


@never_cache
@login_required
@require_GET
def ledger(request):
    form = LedgerFilter(request.GET)
    entries = LedgerEntry.objects.filter(owner_id=request.user.pk)
    if form.is_valid():
        entries = entries.filter(**{k: v for k, v in form.cleaned_data.items() if v})
    else:
        entries = entries.none()
    return render(request, "accounts/ledger.html", {
        "wallet": Account.objects.filter(user=request.user).first(),
        "page": Paginator(entries, 12).get_page(request.GET.get("page")),
        "form": form,
    })

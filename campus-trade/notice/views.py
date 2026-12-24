from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from accounts.access import Role
from accounts.models import Membership
from core import audit

from .forms import NoticeForm
from .models import Notice

MAX_LISTED = 20


@dataclass(frozen=True)
class Scope:
    # 空校区专指平台管理员，普通的空校区成员无法获得此对象。
    campus: str


def notice_admin_membership(user, *, lock=False):
    if not user.is_authenticated or not user.is_active:
        return None
    if user.is_superuser:
        return Scope("")
    managers = Membership.objects.filter(user=user, role=Role.ADMIN).exclude(campus="")
    if lock:
        managers = managers.select_for_update()
    member = managers.first()
    return Scope(member.campus) if member else None


def forbidden_page(request):
    return HttpResponseForbidden(render_to_string("403.html", request=request))


def visible_notices(user):
    """当前访问者可见的已发布公告：全平台公告，加上本校区的公告。"""
    queryset = Notice.objects.filter(status=Notice.Status.PUBLISHED)
    campus = ""
    if getattr(user, "is_authenticated", False):
        campus = Membership.objects.filter(user_id=user.pk).values_list("campus", flat=True).first() or ""
    if not campus:
        return queryset.filter(campus="")
    return queryset.filter(Q(campus="") | Q(campus=campus))


def manageable_notices(member):
    owned = Q(campus=member.campus)
    return Notice.objects.filter(owned | Q(campus="", status=Notice.Status.PUBLISHED))


def can_manage(member, notice):
    return member.campus == notice.campus


class NoticeAdminRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        self.scope = notice_admin_membership(request.user, lock=request.method == "POST")
        if not self.scope:
            return self.handle_no_permission()
        return super().dispatch(request, *args, **kwargs)


class NoticeListView(ListView):
    """公告列表：只展示当前访问者可见的已发布公告。"""

    template_name = "notice/notice_list.html"
    context_object_name = "notices"
    paginate_by = MAX_LISTED

    def get_queryset(self):
        return visible_notices(self.request.user).select_related("author")


class NoticeDetailView(DetailView):
    """公告详情：无权查看与不存在统一返回 404，不泄露校区公告的存在性。

    校区管理员还可以查看自己管理的范围内已撤回的公告。
    """

    template_name = "notice/notice_detail.html"
    context_object_name = "notice"

    def get_queryset(self):
        queryset = visible_notices(self.request.user)
        member = notice_admin_membership(self.request.user)
        if member is not None:
            queryset = Notice.objects.filter(
                Q(pk__in=queryset.values("pk")) | Q(pk__in=manageable_notices(member).values("pk"))
            )
        return queryset.select_related("author")


class NoticeCreateView(NoticeAdminRequiredMixin, CreateView):
    template_name = "notice/notice_form.html"
    form_class = NoticeForm
    success_url = reverse_lazy("notice:notice-list")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        choices = form.fields["scope"].choices
        option = choices[0 if self.scope.campus else 1]
        form.fields["scope"].choices = [option]
        form.initial["scope"] = option[0]
        return form

    def post(self, request, *args, **kwargs):
        if request.POST.get("scope") == "platform" and self.scope.campus:
            return forbidden_page(request)
        return super().post(request, *args, **kwargs)

    @transaction.atomic
    def form_valid(self, form):
        scope = form.cleaned_data["scope"]
        form.instance.campus = self.scope.campus
        form.instance.author = self.request.user
        form.instance.status = Notice.Status.PUBLISHED
        response = super().form_valid(form)
        # SEC: T-11 SR-17 —— 与发布同一事务留痕。
        audit.record(
            "notice.publish",
            f"notice:{form.instance.pk}",
            actor=self.request.user,
            before=scope,
            after=form.instance.status,
        )
        messages.success(self.request, "公告已发布。")
        return response


class NoticeEditView(NoticeAdminRequiredMixin, UpdateView):
    model = Notice
    template_name = "notice/notice_form.html"
    fields = ["title", "body"]
    success_url = reverse_lazy("notice:notice-manage")

    def get_queryset(self):
        qs = Notice.objects.filter(campus=self.scope.campus)
        return qs.select_for_update() if self.request.method == "POST" else qs

    @transaction.atomic
    def form_valid(self, form):
        response = super().form_valid(form)
        audit.record("notice.edit", f"notice:{self.object.pk}", actor=self.request.user,
                     after=",".join(form.changed_data))
        messages.success(self.request, "公告已更新。")
        return response


class NoticeStateView(NoticeAdminRequiredMixin, View):
    """撤回 / 恢复公告：只接受 POST，状态只允许在已发布与已撤回之间切换。"""

    http_method_names = ["post"]
    new_status = ""
    action = ""
    done_message = ""

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        member = self.scope
        notice = get_object_or_404(Notice.objects.select_for_update(), pk=kwargs["pk"])
        if not can_manage(member, notice):
            return forbidden_page(request)
        expected = (
            Notice.Status.PUBLISHED if self.new_status == Notice.Status.WITHDRAWN else Notice.Status.WITHDRAWN
        )
        if notice.status == expected:
            notice.status = self.new_status
            notice.save(update_fields=["status", "updated_at"])
            audit.record(
                self.action, f"notice:{notice.pk}", actor=request.user, before=expected, after=notice.status
            )
            messages.success(request, self.done_message)
        return redirect("notice:notice-manage")


class NoticeWithdrawView(NoticeStateView):
    new_status = Notice.Status.WITHDRAWN
    action = "notice.withdraw"
    done_message = "公告已撤回。"


class NoticeRestoreView(NoticeStateView):
    new_status = Notice.Status.PUBLISHED
    action = "notice.restore"
    done_message = "公告已恢复。"


class NoticeManageView(NoticeAdminRequiredMixin, ListView):
    """校区管理员的公告管理页：本校区与全平台公告（含已撤回），提供撤回与恢复。"""

    template_name = "notice/notice_manage.html"
    context_object_name = "notices"
    paginate_by = MAX_LISTED

    def get_queryset(self):
        member = self.scope
        return (
            manageable_notices(member).select_related("author").order_by("-created_at", "-id")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        member = self.scope
        # 模板无法按主键查字典，直接给每条公告挂上是否可管理的标记。
        for notice in context["notices"]:
            notice.can_manage = can_manage(member, notice)
        return context

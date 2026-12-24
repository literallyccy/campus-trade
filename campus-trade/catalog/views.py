from pathlib import PurePosixPath

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse, reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from accounts.access import Role
from accounts.models import Membership
from orders.models import Order, OrderStatus

from .forms import ProductEditForm, ProductForm
from .models import Product

# 搜索关键词的最大长度，与页面输入框的 maxlength 一致。
SEARCH_MAX_LENGTH = 100
# 与 Product.campus / Membership.campus 的最大长度一致。
CAMPUS_MAX_LENGTH = 32


def clean_campus_param(raw):
    """校区筛选参数：只接受可打印、长度合法的字符串，否则视为不筛选。"""
    campus = (raw or "").strip()
    if campus and (len(campus) > CAMPUS_MAX_LENGTH or not campus.isprintable()):
        return ""
    return campus


def seller_campus(user):
    """卖家所属校区来自数据库记录，不采信请求体（SEC: T-12 SR-04）。"""
    if not getattr(user, "is_authenticated", False):
        return ""
    return Membership.objects.filter(user_id=user.pk).values_list("campus", flat=True).first() or ""


def campus_admin_membership(user):
    """返回可管理本校区商品的校区管理员记录；没有所属校区的管理员没有辖区。"""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return None
    member = Membership.objects.filter(user_id=user.pk, role=Role.ADMIN).first()
    return member if member and member.campus else None


class ProductListView(ListView):
    """在售商品列表（公开页面，无需登录），支持按关键词搜索。

    - 只查询 status=on_sale 的商品，已下架商品不对外展示；
    - select_related 预取卖家，避免逐行查询；
    - 搜索只通过 ORM 的 icontains 完成，参数由框架转义，不拼接 SQL，
      % 和 _ 等 LIKE 通配符也会被转义成普通字符（SEC: T-15 SR-16）；
    - 字段由模板自动转义，不做任何 HTML 拼接（SEC: T-04 SR-14）。
    """

    template_name = "catalog/product_list.html"
    context_object_name = "products"
    paginate_by = 20
    queryset = (
        Product.objects.filter(status=Product.Status.ON_SALE).select_related("seller")
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        self.campus = clean_campus_param(self.request.GET.get("campus", ""))
        if self.campus:
            queryset = queryset.filter(campus=self.campus)
        category = self.request.GET.get("category", "")
        self.category = category if category in dict(Product.CATEGORIES) else ""
        if self.category:
            queryset = queryset.filter(category=self.category)
        raw_query = self.request.GET.get("q", "")
        # 去掉首尾空白并截断到最大长度，超长输入不会导致错误。
        self.query = raw_query.strip()[:SEARCH_MAX_LENGTH]
        if self.query:
            queryset = queryset.filter(
                Q(title__icontains=self.query) | Q(description__icontains=self.query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["query"] = self.query
        context["category"] = self.category
        context["categories"] = (("", "全部"),) + Product.CATEGORIES
        context["category_name"] = dict(Product.CATEGORIES).get(self.category, "在售商品")
        context["campus"] = self.campus
        # 可筛选的校区来自已分配的校区，而不是用户输入。
        context["campuses"] = (
            Membership.objects.exclude(campus="")
            .order_by("campus")
            .values_list("campus", flat=True)
            .distinct()
        )
        return context


def gallery_urls(photo):
    """高分辨率图组按文件名归档，普通单图沿用原图。"""
    if not photo:
        return []
    path = PurePosixPath(photo.name)
    if path.parent != PurePosixPath("products/market100"):
        return [photo.url]
    folder = path.parent / "gallery" / path.stem
    images = [str(folder / f"{index}.webp") for index in (1, 2, 3)]
    return [photo.storage.url(name) for name in images if photo.storage.exists(name)] or [photo.url]


class ProductDetailView(DetailView):
    """商品详情（公开页面）。

    "下单"按钮只对已登录、非卖家本人、且商品在售未被下单的访问者显示；
    这只是界面提示，真正的金额校验、余额冻结与状态判断在订单接口完成（SR-06）。
    """

    model = Product
    context_object_name = "product"
    template_name = "catalog/product_detail.html"

    def get_queryset(self):
        products = super().get_queryset().select_related("seller")
        visible = ~Q(status=Product.Status.WITHDRAWN)
        if self.request.user.is_authenticated:
            visible |= Q(seller=self.request.user)
        return products.filter(visible)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        product = self.object
        user = self.request.user
        context["already_ordered"] = Order.objects.filter(product=product).exclude(status=OrderStatus.CANCELLED).exists()
        context["gallery"] = gallery_urls(product.photo)
        context["similar"] = (
            Product.objects.filter(status=Product.Status.ON_SALE, category=product.category)
            .exclude(pk=product.pk).only("pk", "title", "photo", "price")[:4]
        )
        context["can_order"] = (
            product.status == Product.Status.ON_SALE
            and not context["already_ordered"]
            and user.is_authenticated
            and product.seller_id != user.pk
        )
        context["can_edit"] = (
            product.seller_id == user.pk
            and product.status in (Product.Status.ON_SALE, Product.Status.WITHDRAWN)
            and not context["already_ordered"]
        )
        return context


class ProductCreateView(LoginRequiredMixin, CreateView):
    """发布商品（需登录）。

    - 输入校验由 ModelForm 完成，非法输入返回表单错误而不是 500；
    - 卖家一律取 request.user，表单不含 seller/status 字段（SEC: T-12 SR-04）。
    """

    model = Product
    form_class = ProductForm
    template_name = "catalog/product_form.html"
    success_url = reverse_lazy("catalog:product-list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["seller_campus_name"] = seller_campus(self.request.user)
        return context

    def form_valid(self, form):
        form.instance.seller = self.request.user
        # 校区分区（FR-11）：只取卖家所属校区，请求体中的 campus 不生效。
        form.instance.campus = seller_campus(self.request.user)
        messages.success(self.request, "商品已发布。")
        return super().form_valid(form)


def product_is_editable(product):
    """在售或已撤回、且没有未取消订单的商品才允许编辑（已被下单的商品不能改）。"""
    return (
        product.status in (Product.Status.ON_SALE, Product.Status.WITHDRAWN)
        and not Order.objects.filter(product=product)
        .exclude(status=OrderStatus.CANCELLED)
        .exists()
    )


class ProductUpdateView(LoginRequiredMixin, UpdateView):
    """编辑商品（FR-19）：只有卖家本人可以编辑。

    - 提交时锁定商品行并重新判定是否可编辑，避免旧页面覆盖成交状态；
    - 价格等修改不影响已生成订单的金额快照（订单保存的是下单时的快照）；
    - 校区保持发布时的值；未上传新照片时保留原照片。
    """

    model = Product
    form_class = ProductEditForm
    template_name = "catalog/product_form.html"

    def get_object(self, queryset=None):
        product = get_object_or_404(queryset or Product.objects, pk=self.kwargs["pk"])
        if product.seller_id != self.request.user.pk:
            raise PermissionDenied
        return product

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not product_is_editable(self.object):
            return self.render_blocked(request)
        return super().get(request, *args, **kwargs)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        # 锁定商品行后再判定是否可编辑，避免旧页面覆盖成交状态。
        self.object = self.get_object(queryset=Product.objects.select_for_update())
        if not product_is_editable(self.object):
            return self.render_blocked(request)
        # 照片不在表单中提交时会被置空，先记住原值以便保留。
        self.original_photo = self.object.photo
        form = self.get_form()
        if form.is_valid():
            return self.form_valid(form)
        return self.form_invalid(form)

    def render_blocked(self, request):
        return render(
            request, "catalog/product_edit_blocked.html", {"product": self.object}, status=409
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["edit_mode"] = True
        return context

    def form_valid(self, form):
        if "photo" not in self.request.FILES:
            form.instance.photo = self.original_photo
        messages.success(self.request, "商品已更新。")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("catalog:product-detail", args=[self.object.pk])


class OrderPageView(LoginRequiredMixin, TemplateView):
    """订单详情页的外壳。

    页面本身不查询订单：数据由同源脚本调用订单接口获取，对象级权限（SR-03）
    只在订单接口一处实施，这里不复制判定逻辑。
    """

    template_name = "catalog/order_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["order_id"] = kwargs["order_id"]
        return context


class CampusOverviewView(LoginRequiredMixin, TemplateView):
    """校区管理员的辖区商品总览（FR-12，只读）。

    只统计与列出管理员所属校区的商品，不提供任何修改商品状态的操作：
    商品的撤回与恢复由卖家本人完成，管理员下架商品需先由组长确定状态机方案。
    """

    template_name = "catalog/campus_overview.html"
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        member = campus_admin_membership(request.user)
        if member is None:
            return self.handle_no_permission()
        self.member = member
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        products = Product.objects.filter(campus=self.member.campus)
        counts = {status: 0 for status, _ in Product.Status.choices}
        for row in products.values("status").annotate(total=Count("id")):
            counts[row["status"]] = row["total"]
        context["campus"] = self.member.campus
        context["counts"] = counts
        context["status_rows"] = [(label, counts[code]) for code, label in Product.Status.choices]
        context["total"] = sum(counts.values())
        context["products"] = (
            products.select_related("seller").order_by("-created_at", "-id")[:50]
        )
        return context

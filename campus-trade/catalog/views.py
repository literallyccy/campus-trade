from pathlib import PurePosixPath

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.db.models import Q
from django.urls import reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, TemplateView

from orders.models import Order, OrderStatus

from .forms import ProductForm
from .models import Product

# 搜索关键词的最大长度，与页面输入框的 maxlength 一致。
SEARCH_MAX_LENGTH = 100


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

    def form_valid(self, form):
        form.instance.seller = self.request.user
        messages.success(self.request, "商品已发布。")
        return super().form_valid(form)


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

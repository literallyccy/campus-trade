from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.urls import reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, TemplateView

from orders.models import Order

from .forms import ProductForm
from .models import Product


class ProductListView(ListView):
    """在售商品列表（公开页面，无需登录）。

    - 只查询 status=on_sale 的商品，已下架商品不对外展示；
    - select_related 预取卖家，避免逐行查询；
    - 字段由模板自动转义，不做任何 HTML 拼接（SEC: T-04 SR-14）。
    """

    template_name = "catalog/product_list.html"
    context_object_name = "products"
    paginate_by = 20
    queryset = (
        Product.objects.filter(status=Product.Status.ON_SALE).select_related("seller")
    )


class ProductDetailView(DetailView):
    """商品详情（公开页面）。

    "下单"按钮只对已登录、非卖家本人、且商品在售未被下单的访问者显示；
    这只是界面提示，真正的金额校验、余额冻结与状态判断在订单接口完成（SR-06）。
    """

    model = Product
    context_object_name = "product"
    template_name = "catalog/product_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        product = self.object
        user = self.request.user
        context["already_ordered"] = Order.objects.filter(product=product).exists()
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

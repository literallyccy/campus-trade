from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView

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

from django.views.generic import ListView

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

from django.urls import path

from .views import ProductCreateView, ProductListView

app_name = "catalog"

urlpatterns = [
    # 站点首页即商品列表，也是登录成功后的默认跳转目标。
    path("", ProductListView.as_view(), name="product-list"),
    path("products/new/", ProductCreateView.as_view(), name="product-create"),
]

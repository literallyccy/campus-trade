from django.urls import path

from .views import (
    CampusOverviewView,
    OrderPageView,
    ProductCreateView,
    ProductDetailView,
    ProductListView,
    ProductUpdateView,
)

app_name = "catalog"

urlpatterns = [
    # 站点首页即商品列表，也是登录成功后的默认跳转目标。
    path("", ProductListView.as_view(), name="product-list"),
    path("products/new/", ProductCreateView.as_view(), name="product-create"),
    path("products/<int:pk>/", ProductDetailView.as_view(), name="product-detail"),
    path("products/<int:pk>/edit/", ProductUpdateView.as_view(), name="product-edit"),
    # 订单详情页（页面外壳，数据来自 orders 应用的接口）。
    path("orders/<uuid:order_id>/", OrderPageView.as_view(), name="order-page"),
    # 校区管理员的辖区商品总览（只读）。
    path("campus/", CampusOverviewView.as_view(), name="campus-overview"),
]

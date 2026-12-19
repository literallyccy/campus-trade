from django.urls import path

from . import actions
from orders.views import (
    confirm_order,
    order_create,
    order_detail,
    payment_callback,
)

app_name = 'orders'

urlpatterns = [
    path('<uuid:order_id>/cancel/', actions.cancel, name='cancel'),
    path('<uuid:order_id>/demo-pay/', actions.demo_pay, name='demo_pay'),
    path('<uuid:order_id>/dispute/', actions.dispute, name='dispute'),
    path('<uuid:order_id>/vote/', actions.vote, name='vote'),
    path('<uuid:order_id>/reopen/', actions.reopen, name='reopen'),
    path('disputes/', actions.queue, name='queue'),
    path('topups/', actions.topup, name='topup'),
    path('topups/<uuid:topup_id>/', actions.topup_detail, name='topup_detail'),
    path('topups/<uuid:topup_id>/demo-credit/', actions.demo_credit, name='demo_credit'),
    path('topups/callback/', actions.topup_callback, name='topup_callback'),
    path('', order_create, name='order_create'),
    path('payment/callback/', payment_callback, name='payment_callback'),
    path('<uuid:order_id>/', order_detail, name='order_detail'),
    path('<uuid:order_id>/ship/', actions.ship_order, name='ship_order'),
    path('<uuid:order_id>/confirm/', confirm_order, name='confirm_order'),
    # 无效 UUID 与不可见订单返回相同错误。固定路径必须排在这条路由之前。
    path('<str:invalid_id>/', actions.invalid_order),
]

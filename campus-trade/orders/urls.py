from django.urls import path

from orders.views import (
    confirm_order,
    order_create,
    order_detail,
    payment_callback,
    ship_order,
)

app_name = 'orders'

urlpatterns = [
    path('', order_create, name='order_create'),
    path('payment/callback/', payment_callback, name='payment_callback'),
    path('<uuid:order_id>/', order_detail, name='order_detail'),
    path('<uuid:order_id>/ship/', ship_order, name='ship_order'),
    path('<uuid:order_id>/confirm/', confirm_order, name='confirm_order'),
]

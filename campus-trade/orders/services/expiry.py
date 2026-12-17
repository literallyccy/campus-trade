from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import Account
from catalog.models import Product
from orders.models import Order, OrderStatus

PAYMENT_WINDOW = timedelta(minutes=15)


@transaction.atomic
def expire_order(order_id):
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    if not order or order.status != OrderStatus.PENDING_PAYMENT or order.created_at + PAYMENT_WINDOW > timezone.now():
        return False
    if order.product_id:
        Product.objects.filter(pk=order.product_id).update(status=Product.Status.ON_SALE)
    account = Account.objects.select_for_update().get(user_id=order.buyer_id)
    account.unfreeze(order.amount_snapshot)
    account.save()
    order.status = OrderStatus.CANCELLED
    order.save(update_fields=['status', 'updated_at'])
    return True

import logging
import time

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from django.utils import timezone

from accounts.models import Account, InsufficientBalance, InvariantViolation
from orders.models import Order, OrderStatus
from orders.services.expiry import PAYMENT_WINDOW, expire_order

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = '取消到期未支付订单并解冻。--watch 每 5 秒检查一次，重启后补扫积压订单。'

    def add_arguments(self, parser):
        parser.add_argument('--watch', action='store_true')

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            try:
                self.sweep()
            except OperationalError:
                if not options['watch']:
                    raise
                logger.exception('数据库暂不可用，稍后重试')
            if not options['watch']:
                return
            time.sleep(5)

    def sweep(self):
        due = Order.objects.filter(status=OrderStatus.PENDING_PAYMENT,
                                   created_at__lte=timezone.now() - PAYMENT_WINDOW)
        for order_id in due.order_by('created_at').values_list('pk', flat=True).iterator():
            try:
                if expire_order(order_id):
                    self.stdout.write(f'已取消 {order_id}')
            except (Account.DoesNotExist, InsufficientBalance, InvariantViolation):
                logger.exception('超时订单账户异常，已回滚：%s', order_id)

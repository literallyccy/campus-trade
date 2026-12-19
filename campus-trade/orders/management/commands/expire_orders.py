import logging
import time

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from django.utils import timezone

from accounts.models import Account, InsufficientBalance, InvariantViolation
from orders.models import Dispute, Order, OrderStatus
from orders.services.disputes import escalate_due
from orders.services.order_flow import IllegalTransition
from orders.services.settlement import RECEIPT_WINDOW, auto_confirm
from orders.services.expiry import PAYMENT_WINDOW, expire_order

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = '取消未付、自动收货、逾期争议转人工。--watch 每 5 秒检查一次，重启后补扫积压订单。'

    def add_arguments(self, parser):
        parser.add_argument('--watch', action='store_true')

    def handle(self, *args, **options):
        while True:
            if options['watch']:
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
        now = timezone.now()
        jobs = [
            (Order.objects.filter(status=OrderStatus.PENDING_PAYMENT,
                                  created_at__lte=now - PAYMENT_WINDOW),
             expire_order, '已取消'),
            (Order.objects.filter(status=OrderStatus.SHIPPED,
                                  shipped_at__lte=now - RECEIPT_WINDOW),
             auto_confirm, '已自动收货'),
            (Order.objects.filter(status=OrderStatus.DISPUTED, dispute__deadline__lte=now,
                                  dispute__status=Dispute.Status.OPEN),
             escalate_due, '已转人工'),
        ]
        for candidates, handler, message in jobs:
            for order_id in candidates.order_by('created_at').values_list('pk', flat=True).iterator():
                try:
                    if handler(order_id):
                        self.stdout.write(f'{message} {order_id}')
                except (Account.DoesNotExist, InsufficientBalance, InvariantViolation, IllegalTransition):
                    logger.exception('超时订单账户异常，已回滚：%s', order_id)

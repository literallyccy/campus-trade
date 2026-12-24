"""把指定用户的账户重置为确定的起始余额。

给 D 写测试用：每个用例开始前调用，保证从同一个起点出发。

用法：
    python manage.py init_balance buyer_a 100.00
    python manage.py init_balance buyer_b 0

不传金额时默认 100.00。有冻结款时拒绝重置。
"""
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.models import Account
from core import audit

User = get_user_model()


class Command(BaseCommand):
    help = '仅限本地测试，存在冻结资金时拒绝重置'

    def add_arguments(self, parser):
        parser.add_argument('username', help='用户名')
        parser.add_argument(
            'amount', nargs='?', default='100.00',
            help='可用余额，默认 100.00',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if settings.IS_PRODUCTION:
            raise CommandError('生产环境禁止重置演示余额')
        username = options['username']

        try:
            amount = Decimal(options['amount'])
        except InvalidOperation:
            raise CommandError(f'金额格式不合法：{options["amount"]}')

        if not amount.is_finite() or amount >= 10**10 or amount.as_tuple().exponent < -2:
            raise CommandError('余额必须是有效金额，最多两位小数')
        if amount < 0:
            raise CommandError('金额不能为负数')

        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            raise CommandError(f'用户不存在：{username}')

        account, created = Account.objects.select_for_update().get_or_create(user=user)
        if account.frozen:
            raise CommandError('存在冻结资金，禁止重置')
        delta = amount - account.available
        account.available = amount
        account.frozen = Decimal('0.00')
        account.total = amount
        account.save()
        if delta:
            audit.record('account.reset', f'user:{user.pk}', source='fixture', amount=delta)

        action = '创建并初始化' if created else '重置'
        self.stdout.write(self.style.SUCCESS(
            f'{action} {username}：可用 {account.available} 冻结 {account.frozen} 总额 {account.total}'
        ))

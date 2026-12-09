"""把指定用户的账户重置为确定的起始余额。

给 D 写测试用：每个用例开始前调用，保证从同一个起点出发。

用法：
    python manage.py init_balance buyer_a 100.00
    python manage.py init_balance buyer_b 0

不传金额时默认 100.00。冻结余额与总额一并重置为 0 / 该金额。
"""
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.models import Account

User = get_user_model()


class Command(BaseCommand):
    help = '重置用户账户的可用余额（冻结与总额同步重置）'

    def add_arguments(self, parser):
        parser.add_argument('username', help='用户名')
        parser.add_argument(
            'amount', nargs='?', default='100.00',
            help='可用余额，默认 100.00',
        )

    def handle(self, *args, **options):
        username = options['username']

        try:
            amount = Decimal(options['amount'])
        except InvalidOperation:
            raise CommandError(f'金额格式不合法：{options["amount"]}')

        if amount < 0:
            raise CommandError('金额不能为负数')

        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            raise CommandError(f'用户不存在：{username}')

        account, created = Account.objects.get_or_create(user=user)
        account.available = amount
        account.frozen = Decimal('0.00')
        account.total = amount
        account.save()

        action = '创建并初始化' if created else '重置'
        self.stdout.write(self.style.SUCCESS(
            f'{action} {username}：可用 {account.available} 冻结 {account.frozen} 总额 {account.total}'
        ))

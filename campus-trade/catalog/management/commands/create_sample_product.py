from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import Product


class Command(BaseCommand):
    """创建一件样例商品，供订单联调与演示使用（仅本地开发环境）。"""

    help = "创建一件样例商品（仅本地开发/演示用）；卖家账号不存在时可用 --create-seller 创建一个不可登录的普通用户"

    def add_arguments(self, parser):
        parser.add_argument("--seller", required=True, help="卖家用户名")
        parser.add_argument("--title", default="样例商品：机械键盘", help="商品标题")
        parser.add_argument("--price", default="30.00", help="挂牌价，两位小数")
        parser.add_argument(
            "--condition",
            default=Product.Condition.LIKE_NEW,
            choices=Product.Condition.values,
            help="成色",
        )
        parser.add_argument("--description", default="", help="商品描述")
        parser.add_argument(
            "--create-seller",
            action="store_true",
            help="卖家不存在时创建一个普通用户（不可登录、无任何角色）",
        )

    def handle(self, *args, **options):
        try:
            price = Decimal(options["price"])
        except InvalidOperation:
            raise CommandError(f"价格格式无效：{options['price']!r}（示例：30.00）")

        user_model = get_user_model()
        seller_name = options["seller"]
        with transaction.atomic():
            try:
                seller = user_model.objects.get(username=seller_name)
            except user_model.DoesNotExist:
                if not options["create_seller"]:
                    raise CommandError(
                        f'卖家 "{seller_name}" 不存在：请先创建测试账号（D1），或加 --create-seller'
                    )
                seller = user_model.objects.create_user(username=seller_name, password=None)
                self.stdout.write(f'已创建普通用户 "{seller_name}"（不可登录，无任何角色）')

            product = Product(
                seller=seller,
                title=options["title"],
                price=price,
                condition=options["condition"],
                description=options["description"],
            )
            try:
                # 走完整字段校验，避免脏数据进入样例。
                product.full_clean()
            except ValidationError as exc:
                raise CommandError(f"商品数据未通过校验：{exc.message_dict}")

            product.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"已创建商品 id={product.id} title={product.title} price={product.price} "
                f"status={product.status} seller={seller.username}"
            )
        )
        self.stdout.write("查询方式：Product.objects.get(pk=<商品ID>)，取 .price 与 .seller")

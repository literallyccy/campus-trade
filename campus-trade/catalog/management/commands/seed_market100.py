import json
import time
from uuid import uuid4
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from accounts.models import Account
from catalog.models import Product
from orders.models import OrderStatus
from orders.services.order_flow import transition
from orders.services.ordering import create_order
from orders.services.payment import compute_signature, handle_callback
from orders.services.settlement import settle


def create_purchases(seller, buyer):
    Account.objects.create(user=buyer, available=5000, total=5000)
    for title, completed in [('《数据结构》课程教材', True), ('无线头戴式耳机', False)]:
        product = Product.objects.get(seller=seller, title=title)
        order = create_order(buyer=buyer, product_id=product.pk)
        body = json.dumps({'order_id': str(order.pk), 'amount': str(order.amount_snapshot)})
        ts, nonce = str(int(time.time())), uuid4().hex
        handle_callback(body=body, timestamp=ts, nonce=nonce,
                        signature=compute_signature(body, ts, nonce))
        transition(order.pk, OrderStatus.SHIPPED)
        if completed:
            settle(order.pk, buyer)



class Command(BaseCommand):
    help = '为独立开发库创建一个卖家和 100 件演示商品'

    def add_arguments(self, parser):
        parser.add_argument('--with-orders', action='store_true',
                            help='同时创建中期演示账号和两笔交易，仅用于新的本地演示库')

    @transaction.atomic
    def handle(self, **kwargs):
        if settings.IS_PRODUCTION or not settings.DEBUG:
            raise CommandError('仅限本地开发库')
        users = get_user_model().objects
        demo = kwargs['with_orders']
        if demo and (users.exists() or Product.objects.exists()):
            raise CommandError('带订单的演示只可在全新开发库初始化，已停止。')
        if users.filter(username__in=['campus_gear', 'seller']).exists():
            raise CommandError('演示卖家已存在，跳过以避免覆盖数据。')
        rows = json.loads((settings.BASE_DIR/'catalog/market100.json').read_text(encoding='utf-8'))
        if len(rows)!=100 or not all((settings.MEDIA_ROOT/r[4]).is_file() for r in rows):
            raise CommandError('商品或图片不完整')
        seller = users.create_user('seller' if demo else 'campus_gear')
        Account.objects.create(user=seller)
        for title,desc,state,price,path,_,category in reversed(rows):
            product = Product(seller=seller,title=title,description=desc,price=price,photo=path,category=category,
                condition='like_new' if state=='几乎全新' else 'light_wear')
            product.full_clean()
            product.save()
        if demo:
            create_purchases(seller, users.create_user('buyer'))
            Account.objects.create(user=users.create_user('other'))
            self.stdout.write('已生成 98 件在售商品及 2 笔订单。请用 changepassword 分别设置三个账号的密码。')
        else:
            self.stdout.write('campus_gear 已发布 100 件商品')

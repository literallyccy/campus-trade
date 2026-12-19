"""中期演示脚本：一条命令跑完整条交易链路。

用法（在 campus-trade 目录下，且已启动 PostgreSQL）：
    ./.venv/bin/python demo_callback.py

它按《交易规则与接口约定》的主链路依次演示：

    1. 买家下单          -> 201，余额 100 变 70/30/100
    2. 伪造签名回调      -> 400，订单与余额均不变
    3. 合法回调投递三次  -> processed / duplicate / duplicate，余额仍 70/30/100
    4. 卖家发货          -> 200，shipped
    5. 买家确认收货      -> 200，余额变 70/0/70，卖家可用 +30
    6. 再次确认收货      -> 409，放款不会重复

全程不启动 HTTP 服务，直接调用视图函数，演示时不受 runserver 状态影响。
每一步都同时打印订单状态和账户余额，屏幕上能直接对着对账表看。
"""
import hashlib
import hmac
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.test import Client  # noqa: E402

from accounts.models import Account  # noqa: E402
from catalog.models import Product  # noqa: E402
from orders.models import Order, PaymentCallback  # noqa: E402

SECRET = os.environ['PAYMENT_GATEWAY_SECRET']
CALLBACK_URL = '/api/orders/payment/callback/'
ORDERS_URL = '/api/orders/'
BUYER = 'demo_buyer'
SELLER = 'demo_seller'
PRICE = Decimal('30.00')
INITIAL = Decimal('100.00')


def sign(body, ts, nonce, secret=SECRET):
    msg = f'{body}{ts}{nonce}'.encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def reset():
    """只清理演示账号名下的数据，不碰其他人造的数据。

    删除顺序受外键 PROTECT 约束：回调 -> 订单 -> 商品 -> 账户 -> 用户。
    """
    User = get_user_model()
    PaymentCallback.objects.filter(order__buyer__username=BUYER).delete()
    Order.objects.filter(buyer__username=BUYER).delete()
    Product.objects.filter(seller__username=SELLER).delete()
    Account.objects.filter(user__username__in=[BUYER, SELLER]).delete()
    User.objects.filter(username__in=[BUYER, SELLER]).delete()

    buyer = User.objects.create_user(BUYER)
    seller = User.objects.create_user(SELLER)
    buyer_acc = Account.objects.create(user=buyer)
    Account.objects.create(user=seller)
    buyer_acc.deposit(INITIAL)
    buyer_acc.save()

    product = Product.objects.create(
        seller=seller,
        title='演示商品：机械键盘',
        price=PRICE,
        condition=Product.Condition.LIKE_NEW,
    )
    return buyer, seller, product, buyer_acc


def balances(buyer_acc, seller_acc):
    buyer_acc.refresh_from_db()
    seller_acc.refresh_from_db()
    return (
        f'买家 可用={buyer_acc.available} 冻结={buyer_acc.frozen} 总额={buyer_acc.total} | '
        f'卖家 可用={seller_acc.available}'
    )


def api(client, method, url, payload=None, **headers):
    """调用视图。SERVER_NAME 显式指定为 127.0.0.1，否则会被 ALLOWED_HOSTS 挡下。"""
    kwargs = {'SERVER_NAME': '127.0.0.1', **headers}
    if payload is not None:
        kwargs.update(data=json.dumps(payload), content_type='application/json')
    resp = getattr(client, method)(url, **kwargs)
    try:
        body = resp.json()
    except ValueError:
        body = {'raw': resp.content.decode('utf-8', 'replace')[:120]}
    return resp.status_code, body


def callback(client, order, *, nonce, amount=None, secret=SECRET):
    body = json.dumps({
        'order_id': str(order.id),
        'amount': str(amount if amount is not None else order.amount_snapshot),
    })
    ts = str(int(time.time()))
    return _post_raw(client, body, ts, nonce, secret)


def _post_raw(client, body, ts, nonce, secret):
    signature = sign(body, ts, nonce, secret)
    resp = client.post(
        CALLBACK_URL,
        data=body,
        content_type='application/json',
        HTTP_X_TIMESTAMP=ts,
        HTTP_X_NONCE=nonce,
        HTTP_X_SIGNATURE=signature,
        SERVER_NAME='127.0.0.1',
    )
    try:
        payload = resp.json()
    except ValueError:
        payload = {'raw': resp.content.decode('utf-8', 'replace')[:120]}
    return resp.status_code, payload


def step(title):
    print('=' * 64)
    print(title)
    print('=' * 64)


def main():
    from django.conf import settings
    if settings.IS_PRODUCTION:
        raise SystemExit('本演示只允许在隔离的开发库执行')
    buyer, seller, product, buyer_acc = reset()
    seller_acc = Account.objects.get(user=seller)
    buyer_client = Client()
    buyer_client.force_login(buyer)
    seller_client = Client()
    seller_client.force_login(seller)

    step('第 1 步：买家下单（请求体故意报 1.00，服务端按挂牌价 30.00 冻结）')
    code, body = api(buyer_client, 'post', ORDERS_URL,
                     {'product_id': str(product.id), 'amount': '1.00'})
    print(f'  HTTP {code} {body}')
    order = Order.objects.get(id=body['id'])
    print(f'  {balances(buyer_acc, seller_acc)}')
    print('  结论：金额取商品挂牌价，请求体里的 1.00 被忽略\n')

    step('第 2 步：伪造签名回调')
    code, body = callback(buyer_client, order, nonce='forged-1', secret='wrong-secret')
    order.refresh_from_db()
    print(f'  错误密钥签名 -> HTTP {code} {body}')
    print(f'  订单状态 {order.status} | {balances(buyer_acc, seller_acc)}')
    print('  结论：签名校验拦住伪造，订单与余额均未变化\n')

    step('第 3 步：合法签名 + 同一幂等键投递三次')
    for i in (1, 2, 3):
        code, body = callback(buyer_client, order, nonce='same-nonce')
        order.refresh_from_db()
        print(f'  第 {i} 次 -> HTTP {code} {body}')
        print(f'         订单 {order.status} | {balances(buyer_acc, seller_acc)}')
    print(f'  回调记录条数 {PaymentCallback.objects.filter(order=order).count()}（同一 nonce 只落一行）')
    print('  结论：重复投递不再产生副作用，且回调不动任何余额\n')

    step('第 4 步：卖家发货')
    code, body = api(seller_client, 'post', f'/api/orders/{order.id}/ship/', {'tracking_number': 'DEMO-001'})
    order.refresh_from_db()
    print(f'  HTTP {code} {body}')
    print(f'  订单 {order.status} | {balances(buyer_acc, seller_acc)}\n')

    step('第 5 步：买家确认收货（放款）')
    code, body = api(buyer_client, 'post', f'/api/orders/{order.id}/confirm/')
    order.refresh_from_db()
    print(f'  HTTP {code} {body}')
    print(f'  订单 {order.status} | {balances(buyer_acc, seller_acc)}')
    print('  结论：冻结的钱付给卖家，买家总额同步减少\n')

    step('第 6 步：再次确认收货')
    code, body = api(buyer_client, 'post', f'/api/orders/{order.id}/confirm/')
    order.refresh_from_db()
    print(f'  HTTP {code} {body}')
    print(f'  订单 {order.status} | {balances(buyer_acc, seller_acc)}')
    print('  结论：终态没有出口，放款不会重复\n')

    step('附：幂等键跨订单复用')
    product = Product.objects.create(seller=seller, title='第二件演示商品', price=product.price, condition=product.condition)
    code, body = api(buyer_client, 'post', ORDERS_URL, {'product_id': str(product.id)})
    if code == 201:
        other = Order.objects.get(id=body['id'])
        code, body = callback(buyer_client, other, nonce='same-nonce')
        print(f'  新订单复用 nonce=same-nonce -> HTTP {code} {body}')
        print('  结论：幂等键全局唯一，跨订单复用是冲突而不是重复投递')


if __name__ == '__main__':
    main()

"""充值单和模拟网关。订单支付只改变状态，充值只按本地充值单入账。"""
import json
import re
import time
from decimal import Decimal
from uuid import UUID, uuid4

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Account
from core import audit
from orders.models import TopUp
from .order_flow import IllegalTransition, NotParticipant, locked_order
from .payment import (AmountMismatch, InvalidCallback, NonceConflict, compute_signature,
                      handle_callback, verify_callback)


def demo_enabled():
    return settings.ENABLE_DEMO_GATEWAY and not settings.IS_PRODUCTION


def _demo_payload(payload):
    if not demo_enabled():
        raise NotParticipant
    body = json.dumps(payload, separators=(',', ':'))
    timestamp, nonce = str(int(time.time())), uuid4().hex
    return dict(body=body, timestamp=timestamp, nonce=nonce,
                signature=compute_signature(body, timestamp, nonce))


@transaction.atomic
def demo_pay(order_id, actor):
    order = locked_order(order_id, buyer_id=actor.pk)
    return handle_callback(**_demo_payload({
        'order_id': str(order.pk), 'amount': str(order.amount_snapshot),
    }))


@transaction.atomic
def request_topup(owner, request_id, amount):
    if not isinstance(request_id, str) or not isinstance(amount, str):
        raise ValueError
    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,7})(?:\.[0-9]{1,2})?', amount):
        raise ValueError
    value = Decimal(amount)
    if value <= 0:
        raise ValueError
    row, created = TopUp.objects.get_or_create(
        owner=owner, request_id=UUID(request_id), defaults={'amount': value})
    if row.amount != value:
        raise IllegalTransition('同一请求号的金额不能变更')
    if created:
        audit.record('topup.create', f'topup:{row.pk}', actor=owner,
                     amount=value, after='pending')
    return row, created


@transaction.atomic
def credit(*, body, timestamp, nonce, signature):
    # SEC: T-01 SR-07, T-03 SR-08. 两类通知的字段集合互斥。
    verify_callback(body=body, timestamp=timestamp, nonce=nonce, signature=signature)
    try:
        data = json.loads(body)
        if (not isinstance(data, dict) or set(data) != {'topup_id', 'amount', 'kind'}
                or data['kind'] != 'topup' or not isinstance(data['topup_id'], str)
                or not nonce.strip() or len(nonce) > 128 or '\x00' in nonce):
            raise InvalidCallback
        row = TopUp.objects.select_for_update().get(pk=UUID(data['topup_id']))
    except (ValueError, RecursionError, TopUp.DoesNotExist) as exc:
        raise InvalidCallback from exc
    if data['amount'] != str(row.amount):
        raise AmountMismatch
    if row.credited_at:
        if row.nonce != nonce:
            raise NonceConflict
        return {'status': 'duplicate', 'topup_id': str(row.pk)}
    try:
        with transaction.atomic():
            row.credited_at, row.nonce = timezone.now(), nonce
            row.save(update_fields=['credited_at', 'nonce'])
    except IntegrityError:
        if TopUp.objects.filter(nonce=nonce).exists():
            raise NonceConflict from None
        raise
    account, _ = Account.objects.select_for_update().get_or_create(user_id=row.owner_id)
    if account.total + row.amount >= Decimal('10000000000'):
        raise IllegalTransition('余额超出账户上限')
    account.deposit(row.amount)
    account.save()
    audit.record('topup.credit', f'topup:{row.pk}', source='gateway',
                 amount=row.amount, before='pending', after='credited')
    return {'status': 'processed', 'topup_id': str(row.pk)}


@transaction.atomic
def demo_credit(topup_id, owner):
    row = TopUp.objects.select_for_update().filter(pk=topup_id, owner=owner).first()
    if not row:
        raise NotParticipant
    return credit(**_demo_payload({'kind': 'topup', 'topup_id': str(row.pk), 'amount': str(row.amount)}))

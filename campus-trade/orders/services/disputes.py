"""SEC: T-08 SR-12, T-14 SR-13. 裁决、余额和审计在同一事务提交。"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.access import Role, has_role
from accounts.models import Account, Membership
from core import audit
from orders.models import Dispute, Evidence, OrderStatus, Vote
from .order_flow import IllegalTransition, NotParticipant, advance_locked, locked_order
from .settlement import _release_locked

REVIEW_WINDOW = timedelta(hours=24)
MAX_EVIDENCE_PER_PARTY = 10  # 各方在每一轮单独计数。


@transaction.atomic
def open_dispute(order_id, actor, reason):
    order = locked_order(order_id)
    if actor.pk not in (order.buyer_id, order.seller_id):
        raise NotParticipant
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500 or '\x00' in reason:
        raise ValueError
    advance_locked(order, OrderStatus.DISPUTED, 'dispute.open', actor=actor)
    return Dispute.objects.create(order=order, requester=actor, reason=reason.strip(),
                                  deadline=timezone.now() + REVIEW_WINDOW)


def _case(order):
    try:
        return Dispute.objects.select_for_update().get(order=order)
    except Dispute.DoesNotExist:
        raise NotParticipant from None


def _manual(case, action):
    case.status = Dispute.Status.MANUAL
    case.save(update_fields=['status'])
    audit.record(action, f'order:{case.order_id}', source='system',
                 before=Dispute.Status.OPEN, after=case.status)


@transaction.atomic
def escalate_due(order_id):
    order = locked_order(order_id)
    if order.status != OrderStatus.DISPUTED:
        return False
    case = _case(order)
    if case.status != Dispute.Status.OPEN or case.deadline > timezone.now():
        return False
    _manual(case, 'dispute.timeout')
    return True


@transaction.atomic
def reopen(order_id, actor):
    """人工复核只能启动新一轮，旧票保留且不计入新一轮。"""
    order = locked_order(order_id)
    if not actor.is_superuser or not actor.is_active or actor.pk in (order.buyer_id, order.seller_id):
        raise NotParticipant
    case = _case(order)
    if order.status != OrderStatus.DISPUTED or case.status != Dispute.Status.MANUAL:
        raise IllegalTransition
    case.review_round += 1
    case.status = Dispute.Status.OPEN
    case.deadline = timezone.now() + REVIEW_WINDOW
    case.save(update_fields=['review_round', 'status', 'deadline'])
    audit.record('dispute.reopen', f'order:{order.pk}', actor=actor,
                 before=Dispute.Status.MANUAL, after=case.status)
    return case


def clean_explanation(text, limit=500):
    if not isinstance(text, str):
        raise ValueError
    text = text.replace('\r\n', '\n').strip()
    if not text or len(text) > limit or any(
        not ch.isprintable() and ch not in '\n\t\u3000' for ch in text
    ):
        raise ValueError
    return text


@transaction.atomic
def submit_evidence(order_id, actor, review_round, body, photo=None):
    # 先锁订单再锁争议，与投票串行，避免两位复核人员收到不同的材料。
    order = locked_order(order_id)
    if (not actor.is_active or actor.pk not in (order.buyer_id, order.seller_id)
            or has_role(actor, Role.AUDITOR)):
        raise NotParticipant
    case = _case(order)
    if (order.status != OrderStatus.DISPUTED or case.status != Dispute.Status.OPEN
            or review_round != case.review_round or case.deadline <= timezone.now()
            or case.votes.filter(review_round=case.review_round).exists()):
        raise IllegalTransition
    if case.evidence.filter(author=actor, review_round=review_round).count() >= MAX_EVIDENCE_PER_PARTY:
        raise IllegalTransition('本轮举证数量已达上限')
    row = Evidence.objects.create(dispute=case, author=actor, review_round=review_round,
                                  body=clean_explanation(body, 1000), photo=photo)
    audit.record('dispute.evidence', f'order:{order.pk}', actor=actor,
                 before=str(review_round), after=f'evidence:{row.pk}')
    return row


@transaction.atomic
def vote(order_id, actor, decision, review_round, reason, evidence_count=0):
    order = locked_order(order_id)
    if not has_role(actor, Role.ARBITRATOR) or actor.pk in (order.buyer_id, order.seller_id):
        raise NotParticipant
    case = _case(order)
    if (order.status != OrderStatus.DISPUTED or case.status != Dispute.Status.OPEN
            or case.review_round != review_round):
        raise IllegalTransition
    previous = case.votes.filter(review_round=case.review_round).first()
    # 按用户编号锁住本轮参与者的资格，确保撤权与裁决有确定的先后次序。
    participants = [actor.pk]
    if previous:
        participants.append(previous.arbitrator_id)
    active = set(
        Membership.objects.select_for_update(of=('self',)).filter(
            user_id__in=participants, user__is_active=True, role=Role.ARBITRATOR
        ).order_by('user_id').values_list('user_id', flat=True)
    )
    if actor.pk not in active:
        raise NotParticipant
    if case.deadline <= timezone.now():
        # 正常返回使转人工的记录生效，调用方回应 409。
        _manual(case, 'dispute.timeout')
        return case, False
    if decision not in Vote.Decision.values:
        raise ValueError
    reason = clean_explanation(reason)
    # 材料只追加。首票前若新增举证，复核人必须刷新并核对最新材料。
    if type(evidence_count) is not int or evidence_count < 0:
        raise ValueError
    if case.evidence.count() != evidence_count:
        raise IllegalTransition('材料已更新，请重新核对')
    if previous and previous.arbitrator_id == actor.pk:
        raise IllegalTransition('同一人不能重复投票')
    Vote.objects.create(dispute=case, arbitrator=actor, decision=decision, reason=reason,
                        review_round=case.review_round)
    audit.record('dispute.vote', f'order:{order.pk}', actor=actor,
                 before=str(case.review_round), after=decision)
    if previous is None:
        return case, True
    if previous.decision != decision or previous.arbitrator_id not in active:
        _manual(case, 'dispute.escalate')
        return case, True

    if decision == Vote.Decision.RELEASE:
        _release_locked(order, 'dispute.release', actor=actor, source='review')
    else:
        buyer = Account.objects.select_for_update().get(user_id=order.buyer_id)
        buyer.unfreeze(order.amount_snapshot)
        buyer.save()
        # 实物是否退回需另行确认，退款不自动恢复挂牌。
        advance_locked(order, OrderStatus.REFUNDED, 'dispute.refund', actor=actor, source='review')
    case.status = Dispute.Status.RESOLVED
    case.resolved_at = timezone.now()
    case.save(update_fields=['status', 'resolved_at'])
    return case, True

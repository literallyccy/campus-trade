import math

from django.db import transaction
from django.utils import timezone

from orders.models import OrderSubmissionWindow


@transaction.atomic
def submission_retry_after(buyer):
    window, _ = OrderSubmissionWindow.objects.select_for_update().get_or_create(buyer=buyer)
    now = timezone.now().timestamp()
    recent = [stamp for stamp in window.timestamps if stamp > now - 60]
    if len(recent) >= 10:
        return max(1, math.ceil(recent[0] + 60 - now))
    window.timestamps = recent + [now]
    window.save(update_fields=['timestamps'])
    return 0

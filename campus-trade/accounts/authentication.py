import math
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from core import audit
from .models import LoginFailures


class LockingBackend(ModelBackend):
    """Serialize password checks for the same normalized username across workers."""

    @transaction.atomic
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        username = get_user_model().normalize_username(username)
        key = salted_hmac('login-failures', username, algorithm='sha256').hexdigest()
        # 未注册名称共用有限的独立计数槽，避免任意输入导致表无限增长。
        # 这些槽与真实账号的完整摘要在主键空间内不重叠。
        if not get_user_model().objects.filter(username=username).exists():
            key = 'unknown:' + key[:3]
        tracker, _ = LoginFailures.objects.select_for_update().get_or_create(identity=key)
        now = timezone.now()
        if tracker.locked_until and tracker.locked_until > now:
            if request is not None:
                request.login_retry_after = math.ceil((tracker.locked_until - now).total_seconds())
            return None
        if tracker.locked_until:
            tracker.failures = 0
            tracker.locked_until = None
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            tracker.failures += 1
            if tracker.failures == 5:
                tracker.locked_until = timezone.now() + timedelta(minutes=10)
            audit.record('login.locked' if tracker.failures == 5 else 'login.failed',
                         f'identity:{key}', source='auth')
        else:
            tracker.failures = 0
        tracker.save(update_fields=['failures', 'locked_until'])
        return user


class LoginRetryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        retry = getattr(request, 'login_retry_after', None)
        if retry is not None:
            response.status_code = 429
            response['Retry-After'] = str(retry)
        return response

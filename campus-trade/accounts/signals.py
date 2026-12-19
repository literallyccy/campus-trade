from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.db import transaction
from django.dispatch import receiver
from core import audit


@receiver(user_logged_in)
@transaction.atomic
def login_record(sender, user, **kwargs):
    audit.record('login.success', f'user:{user.pk}', actor=user)


@receiver(user_logged_out)
@transaction.atomic
def logout_record(sender, user, **kwargs):
    if user is not None:
        audit.record('logout', f'user:{user.pk}', actor=user)

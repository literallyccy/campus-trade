from django.conf import settings
from django.contrib.auth import views as auth_views
from django.urls import path

from .views import LoginView
from . import security, user_pages
from .market import mine, change_listing

app_name = "accounts"

urlpatterns = [
    path('register/', security.register, name='register'),
    path('password/change/', security.password_change, name='password_change'),
    path('api/me/', security.profile, name='profile'),
    path('api/access/<int:user_id>/', security.set_role, name='set_role'),
    path('api/audit/', security.events, name='events'),
    path("me/", mine, name="mine"),
    path("me/wallet/", user_pages.wallet, name="wallet"),
    path("me/wallet/ledger/", user_pages.ledger, name="ledger"),
    path("me/wallet/<uuid:topup_id>/confirm/", user_pages.confirm_credit, name="confirm-credit"),
    path("me/listings/<int:pk>/<str:action>/", change_listing, name="change-listing"),
    path("login/", LoginView.as_view(), name="login"),
    # Django 5 起登出只接受 POST，并要求 CSRF 令牌（防跨站触发登出）。
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]


if settings.ENABLE_LEAVE:
    from .leave_urls import urlpatterns as leave_patterns
    urlpatterns += leave_patterns

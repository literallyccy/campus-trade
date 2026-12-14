from django.contrib.auth import views as auth_views
from django.urls import path

from .views import LoginView
from .market import mine, change_listing

app_name = "accounts"

urlpatterns = [
    path("me/", mine, name="mine"),
    path("me/listings/<int:pk>/<str:action>/", change_listing, name="change-listing"),
    path("login/", LoginView.as_view(), name="login"),
    # Django 5 起登出只接受 POST，并要求 CSRF 令牌（防跨站触发登出）。
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]

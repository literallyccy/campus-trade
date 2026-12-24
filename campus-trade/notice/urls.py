from django.urls import path

from .views import (
    NoticeCreateView,
    NoticeDetailView,
    NoticeEditView,
    NoticeListView,
    NoticeManageView,
    NoticeRestoreView,
    NoticeWithdrawView,
)

app_name = "notice"

urlpatterns = [
    path("", NoticeListView.as_view(), name="notice-list"),
    path("manage/", NoticeManageView.as_view(), name="notice-manage"),
    path("new/", NoticeCreateView.as_view(), name="notice-create"),
    path("<int:pk>/", NoticeDetailView.as_view(), name="notice-detail"),
    path("<int:pk>/edit/", NoticeEditView.as_view(), name="notice-edit"),
    path("<int:pk>/withdraw/", NoticeWithdrawView.as_view(), name="notice-withdraw"),
    path("<int:pk>/restore/", NoticeRestoreView.as_view(), name="notice-restore"),
]

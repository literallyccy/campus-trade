from django.urls import path

from .views import OrderNotesView

app_name = "notes"

urlpatterns = [
    path("", OrderNotesView.as_view(), name="order-notes"),
]

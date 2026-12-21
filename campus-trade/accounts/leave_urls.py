from django.urls import path

from . import leave

urlpatterns = [
    path('api/leave/', leave.requests, name='leave_list'),
    path('api/leave/<int:pk>/review/', leave.review, name='leave_review'),
]

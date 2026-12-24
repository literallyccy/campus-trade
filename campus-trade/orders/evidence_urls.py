from django.urls import path

from . import evidence_views

app_name = 'evidence'
urlpatterns = [
    path('<uuid:order_id>/', evidence_views.case_detail, name='case'),
    path('<uuid:order_id>/images/<uuid:pk>/', evidence_views.image, name='image'),
]

from django.urls import path

from . import staff_pages

app_name = 'staff'
urlpatterns = [
    path('disputes/', staff_pages.disputes, name='disputes'),
    path('disputes/<uuid:order_id>/', staff_pages.case_detail, name='case'),
    path('audit/', staff_pages.audit_events, name='audit'),
]

from django.urls import path
from . import district

app_name = 'district'
urlpatterns = [
    path('', district.index, name='index'),
    path('divisions/', district.division, name='create'),
    path('divisions/<int:pk>/', district.division, name='edit'),
    path('<int:pk>/', district.place, name='place'),
]

from django.urls import path
from . import inbox

app_name = 'inbox'
urlpatterns = [
    path('', inbox.index, name='index'),
    path('unread/', inbox.count, name='count'),
    path('read-all/', inbox.read_all, name='read-all'),
    path('<int:pk>/open/', inbox.open_message, name='open'),
]

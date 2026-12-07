from django.contrib import admin
from django.http import HttpResponse
from django.urls import path


def health(request):
    """最小健康检查页：用于确认 runserver 与数据库连接都正常。"""
    from django.db import connection

    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT version()')
            version = cursor.fetchone()[0]
        db_status = f'OK — {version.split(",")[0]}'
    except Exception as exc:  # noqa: BLE001 — 环境自检需要把错误展示出来
        db_status = f'FAILED — {exc}'

    return HttpResponse(
        '<h1>campus-trade · 开发环境</h1>'
        f'<p>Django: OK</p><p>PostgreSQL: {db_status}</p>',
        content_type='text/html; charset=utf-8',
    )


urlpatterns = [
    path('admin/', admin.site.urls),
    path('health/', health, name='health'),
]

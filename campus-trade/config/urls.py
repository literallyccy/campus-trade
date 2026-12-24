import logging

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.db import DatabaseError, connection, transaction
from django.http import HttpResponse
from django.urls import include, path


logger = logging.getLogger(__name__)


@transaction.non_atomic_requests
def health(request):
    """检查 Django 能否向默认数据库执行查询。"""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        logger.exception("PostgreSQL 健康检查失败")
        return HttpResponse("Django: OK\nPostgreSQL: FAILED", status=503,
                            content_type="text/plain; charset=utf-8")

    return HttpResponse("Django: OK\nPostgreSQL: OK",
                        content_type="text/plain; charset=utf-8")


urlpatterns = [
    path('inbox/', include('core.inbox_urls')),
    path('evidence/', include('orders.evidence_urls')),
    path('staff/', include('core.staff_urls')),
    path('campus/members/', include('accounts.district_urls')),
    path('admin/', admin.site.urls),
    path('health/', health, name='health'),
    path('api/orders/', include('orders.urls')),
    path('', include('accounts.urls')),  # /login/、/logout/
    path('', include('catalog.urls')),  # /（商品列表）
    path('notices/', include('notice.urls')),  # 平台公告
    path('orders/<uuid:order_id>/notes/', include('notes.urls')),  # 订单留言
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

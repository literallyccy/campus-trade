from django.contrib import admin

from .models import Notice


@admin.register(Notice)
class NoticeAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "campus", "status", "author", "created_at")
    list_filter = ("status", "campus")
    search_fields = ("title", "body", "author__username")

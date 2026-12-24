"""受控角色分配与 API 共用同一项校验和审计。"""
from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied

from .access import Role, assign
from .models import Membership


class MembershipForm(forms.ModelForm):
    role = forms.ChoiceField(label='角色', choices=Role.choices)
    campus = forms.CharField(label='校区', max_length=32, required=False)

    class Meta:
        model = Membership
        fields = ('user', 'role', 'campus')

    def clean(self):
        values = super().clean()
        if values.get('role') == Role.ADMIN and not values.get('campus'):
            self.add_error('campus', '校区管理员必须分配校区。')
        return values


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    form = MembershipForm
    list_display = ('user', 'role', 'campus')
    list_select_related = ('user',)
    search_fields = ('user__username', 'campus')
    list_filter = ('role',)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return ('user',) if obj else ()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'user':
            kwargs['queryset'] = db_field.remote_field.model.objects.filter(
                is_active=True, is_staff=False, is_superuser=False, membership__isnull=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        try:
            saved = assign(request.user, obj.user_id, obj.role, obj.campus)
        except (ValueError, PermissionError) as exc:
            raise PermissionDenied from exc
        obj.pk = saved.pk
        obj.refresh_from_db()

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import AuditEvent
from .access import assign, Role
from .models import Division, Membership


class CampusManagementTests(TestCase):
    def setUp(self):
        def member(name, campus, role=Role.MEMBER):
            user = get_user_model().objects.create_user(name)
            return Membership.objects.create(user=user, role=role, campus=campus)
        self.admin = member('manager', 'A', Role.ADMIN)
        self.local = member('alice', 'A')
        self.other = member('bob', 'B')
        self.audit = member('audit', 'A', Role.AUDITOR)
        self.client.force_login(self.admin.user)
        self.unit = Division.objects.create(campus='A', name='计算机学院')
        self.foreign = Division.objects.create(campus='B', name='文学院')
        self.index = reverse('district:index')

    def place(self, member, unit):
        return self.client.post(reverse('district:place', args=[member.pk]),
                                {'division': unit.pk if unit else '', 'role': 'campus_admin'})

    def test_scope_and_navigation(self):
        page = self.client.get(self.index)
        self.assertContains(page, 'alice')
        self.assertNotContains(page, 'bob')
        self.assertNotContains(page, '文学院')
        self.client.force_login(self.local.user)
        self.assertEqual(self.client.get(self.index).status_code, 403)
        self.assertEqual(self.place(self.local, self.unit).status_code, 403)
        self.assertNotContains(self.client.get('/'), '公告管理')
        self.assertContains(self.client.get('/'), 'href="/notices/"')

    def test_blocks_foreign_units_foreign_members_and_privileged_members(self):
        for member, unit in [(self.local, self.foreign), (self.other, self.unit),
                             (self.admin, self.unit), (self.audit, self.unit)]:
            self.assertEqual(self.place(member, unit).status_code, 403)
        self.assertEqual(self.client.post(reverse('district:edit', args=[self.foreign.pk]),
                                          {'name': 'new'}).status_code, 403)
        self.assertFalse(Membership.objects.filter(division__isnull=False).exists())

    def test_division_lifecycle(self):
        self.client.post(reverse('district:create'), {'name': '测试', 'campus': 'B'})
        self.assertTrue(Division.objects.filter(name='测试', campus='A').exists())
        self.assertEqual(self.place(self.local, self.unit).status_code, 302)
        self.local.refresh_from_db()
        self.assertEqual(self.local.role, Role.MEMBER)
        self.assertEqual(self.local.division, self.unit)
        url = reverse('district:edit', args=[self.unit.pk])
        self.client.post(url, {'name': '新学院'})
        self.client.post(url, {'operation': 'remove'})
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.name, '新学院')
        self.place(self.local, None)
        self.client.post(url, {'operation': 'remove'})
        self.assertFalse(Division.objects.filter(pk=self.unit.pk).exists())
        self.assertEqual(AuditEvent.objects.filter(action='division.assign').count(), 2)

    def test_moving_user_removes_previous_division(self):
        self.place(self.local, self.unit)
        root = get_user_model().objects.create_superuser(username='root')
        assign(root, self.local.user_id, Role.MEMBER, 'B')
        self.local.refresh_from_db()
        self.assertIsNone(self.local.division)

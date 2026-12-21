from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings

from accounts.access import Role, manages
from accounts.models import Account, Membership, LoginFailures
from core.models import AuditEvent

User = get_user_model()


class IdentityTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user('ordinary')
        self.root = User.objects.create_superuser('operator', password=None)

    def test_registration_defaults_and_rejected_inputs(self):
        data = {'username': 'new_buyer', 'password1': '12345678', 'password2': '12345678',
                'role': 'arbitrator', 'campus': 'any', 'is_staff': 'on'}
        self.assertEqual(self.client.post('/register/', data).status_code, 400)
        data.update(password1='local-Only-965412', password2='local-Only-965412')
        self.assertEqual(self.client.post('/register/', data).status_code, 201)
        new = User.objects.get(username='new_buyer')
        self.assertEqual((new.account.total, new.membership.role, new.membership.campus,
                          new.is_staff), (0, 'member', '', False))
        self.assertEqual(self.client.post('/register/', data).status_code, 400)

    def test_old_sessions_end_on_password_change(self):
        self.member.set_password('initial-lab-pass-16')
        self.member.save()
        other = Client()
        for browser in (self.client, other):
            browser.force_login(self.member)
        response = self.client.post('/password/change/', {
            'old_password': 'initial-lab-pass-16',
            'new_password1': 'final-Lab-credential-582', 'new_password2': 'final-Lab-credential-582',
        })
        self.assertEqual(response.status_code, 200)
        for browser in (self.client, other):
            self.assertEqual(browser.get('/api/me/').status_code, 401)
        self.assertTrue(self.client.login(username='ordinary', password='final-Lab-credential-582'))

    def test_csrf_required(self):
        browser = Client(enforce_csrf_checks=True)
        self.assertEqual(browser.post('/register/').status_code, 403)
        browser.force_login(self.root)
        self.assertEqual(browser.post(f'/api/access/{self.member.pk}/').status_code, 403)

    def test_login_lock_and_recovery(self):
        from django.utils import timezone
        self.member.set_password('login-lab-1568')
        self.member.save()
        for i in range(5):
            r = self.client.post('/login/', {'username': 'ordinary', 'password': 'invalid'})
            self.assertEqual(r.status_code, 200)
        login = {'username': 'ordinary', 'password': 'login-lab-1568'}
        r = self.client.post('/login/', login)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(0 < int(r['Retry-After']) <= 600)
        self.assertEqual(AuditEvent.objects.filter(action='login.locked').count(), 1)
        LoginFailures.objects.update(locked_until=timezone.now())
        self.assertEqual(self.client.post('/login/', login).status_code, 302)

    def test_scoped_role_and_no_self_grant(self):
        url = f'/api/access/{self.member.pk}/'
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(url, {'role': Role.ADMIN, 'campus': 'A'}).status_code, 403)
        self.client.force_login(self.root)
        self.assertEqual(self.client.post(url, {'role': Role.ADMIN}).status_code, 400)
        self.assertEqual(self.client.post(url, {'role': Role.ADMIN, 'campus': 'A'}).status_code, 200)
        self.assertTrue(manages(self.member, 'A'))
        self.assertFalse(manages(self.member, 'B'))
        self.assertEqual(AuditEvent.objects.get(action='role.change').after, 'campus_admin/A')

    def test_read_only_and_audit_visibility(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get('/api/audit/').status_code, 403)
        Membership.objects.create(user=self.member, role=Role.AUDITOR)
        r = self.client.get('/api/audit/?action=login.success')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['events'][0]['actor_id'], self.member.pk)
        for path in ['/products/new/', '/api/orders/', '/api/orders/topups/', '/api/audit/']:
            self.assertEqual(self.client.post(path).status_code, 403)
        self.assertEqual(self.client.post('/logout/').status_code, 302)

    def test_db_guards_and_audit_rollback(self):
        self.client.force_login(self.root)
        log = AuditEvent.objects.all()
        with self.assertRaises(IntegrityError), transaction.atomic():
            log.update(action='changed')
        with self.assertRaises(IntegrityError), transaction.atomic():
            log.delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.create(user=self.member, available=Decimal('0.01'))
        with patch('core.audit.record', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(f'/api/access/{self.member.pk}/', {'role': 'auditor'})
        self.assertFalse(Membership.objects.filter(user=self.member).exists())


    def test_admin_assigns_role_with_audit(self):
        url = '/admin/accounts/membership/'
        self.client.force_login(self.root)
        result = self.client.post(url+'add/', {'user': self.member.pk, 'role': 'auditor', 'campus': ''})
        self.assertEqual(result.status_code, 302)
        entry = Membership.objects.get(user=self.member)
        self.assertEqual(entry.role, 'auditor')
        self.assertEqual(self.client.post(url+f'{entry.pk}/change/',
                                          {'role': 'member', 'campus': 'X'}).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual((entry.role, entry.campus), ('member', 'X'))
        self.assertEqual(AuditEvent.objects.filter(action='role.change').count(), 2)
        self.assertEqual(self.client.post(url+f'{entry.pk}/delete/', {'post': 'yes'}).status_code, 403)

    def test_auditor_can_read_but_cannot_reassign(self):
        self.client.force_login(self.member)
        self.client.get('/api/me/')
        assigned = Client()
        assigned.force_login(self.root)
        assigned.post(f'/api/access/{self.member.pk}/', {'role': 'auditor'})
        self.assertEqual(self.client.get('/api/audit/').status_code, 200)
        self.assertEqual(self.client.post('/api/orders/').status_code, 403)
        assigned.post(f'/api/access/{self.member.pk}/', {'role': 'member'})
        self.assertEqual(self.client.get('/api/audit/').status_code, 403)


@override_settings(ROOT_URLCONF='accounts.leave_urls', ENABLE_LEAVE=True)
class LeaveTests(TestCase):
    def test_campus_approval_and_no_self_review(self):
        applicant, local, remote = [User.objects.create_user(name) for name in ['p', 'local', 'remote']]
        for person in (applicant, local, remote):
            Membership.objects.create(user=person, role=Role.ADMIN,
                                      campus='B' if person == remote else 'A')
        self.client.force_login(applicant)
        data = {'start': '2026-12-21', 'end': '2026-12-22', 'reason': '课程冲突', 'campus': 'B'}
        result = self.client.post('/api/leave/', data)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json()['campus'], 'A')
        url = f"/api/leave/{result.json()['id']}/review/"
        self.assertEqual(self.client.post(url, {'decision': 'approved'}).status_code, 403)
        self.client.force_login(remote)
        self.assertEqual(self.client.get('/api/leave/?scope=pending').json()['requests'], [])
        self.assertEqual(self.client.post(url, {'decision': 'approved'}).status_code, 403)
        self.client.force_login(local)
        self.assertEqual(len(self.client.get('/api/leave/?scope=pending').json()['requests']), 1)
        self.assertEqual(self.client.post(url, {'decision': 'approved'}).status_code, 200)
        self.assertEqual(self.client.post(url, {'decision': 'rejected'}).status_code, 409)
        self.client.force_login(applicant)
        self.assertEqual(self.client.get('/api/leave/').json()['requests'][0]['status'], 'approved')

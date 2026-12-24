"""平台公告（FR-13）的测试：可见范围、服务端权限、留痕与转义。"""
import re

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Membership
from core.models import AuditEvent
from notice.models import Notice

User = get_user_model()
PASSWORD = "Correct-Pass-123"
INLINE_HTML = re.compile(rb"<script(?![^>]*\bsrc=)[^>]*>|<style[^>]*>|\sstyle=", re.I)
Role = Membership.Role


def make_user(username, role=None, campus=""):
    user = User.objects.create_user(username=username, password=PASSWORD)
    if role is not None:
        Membership.objects.create(user=user, role=role, campus=campus)
    return user


def make_notice(author, title, body="正文", campus="", status=Notice.Status.PUBLISHED):
    return Notice.objects.create(title=title, body=body, campus=campus, author=author, status=status)


class NoticeVisibilityTests(TestCase):
    def setUp(self):
        self.admin_a = make_user("admin_a", Role.ADMIN, "A")
        self.admin_b = make_user("admin_b", Role.ADMIN, "B")
        self.member_a = make_user("member_a", Role.MEMBER, "A")
        self.platform = make_notice(self.admin_a, "全平台公告", campus="")
        self.campus_a = make_notice(self.admin_a, "A 校区公告", campus="A")
        self.campus_b = make_notice(self.admin_b, "B 校区公告", campus="B")
        self.withdrawn = make_notice(self.admin_a, "已撤回公告", campus="A", status=Notice.Status.WITHDRAWN)
        self.list_url = reverse("notice:notice-list")

    def listed_titles(self, response):
        return [notice.title for notice in response.context["notices"]]

    def test_anonymous_sees_only_platform_wide_published_notices(self):
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.listed_titles(response), ["全平台公告"])

    def test_member_sees_platform_and_own_campus_notices(self):
        self.client.force_login(self.member_a)

        response = self.client.get(self.list_url)

        self.assertEqual(sorted(self.listed_titles(response)), ["A 校区公告", "全平台公告"])

    def test_other_campus_admin_does_not_see_foreign_campus_notice(self):
        self.client.force_login(self.admin_b)

        response = self.client.get(self.list_url)

        self.assertEqual(sorted(self.listed_titles(response)), ["B 校区公告", "全平台公告"])

    def test_hidden_detail_is_404_same_as_missing(self):
        self.client.force_login(self.member_a)
        detail = lambda notice: self.client.get(reverse("notice:notice-detail", args=[notice.pk]))  # noqa: E731

        self.assertEqual(detail(self.campus_a).status_code, 200)
        self.assertEqual(detail(self.campus_b).status_code, 404)
        self.assertEqual(detail(self.withdrawn).status_code, 404)
        self.assertEqual(self.client.get("/notices/999999/").status_code, 404)

    def test_admin_can_open_withdrawn_notice_within_scope(self):
        self.client.force_login(self.admin_a)

        response = self.client.get(reverse("notice:notice-detail", args=[self.withdrawn.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "已撤回")

    def test_notice_body_is_escaped_and_pages_have_no_inline_code(self):
        make_notice(self.admin_a, "脚本测试", body="<script>alert(1)</script>", campus="")
        response = self.client.get(self.list_url)
        detail = self.client.get(reverse("notice:notice-detail", args=[Notice.objects.get(title="脚本测试").pk]))

        self.assertNotContains(detail, "<script>alert(1)</script>")
        self.assertContains(detail, "&lt;script&gt;alert(1)&lt;/script&gt;")
        for page in (response, detail):
            self.assertIsNone(INLINE_HTML.search(page.content))


class NoticeCreateTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin_a", Role.ADMIN, "A")
        self.url = reverse("notice:notice-create")
        self.valid = {"title": "寒假交易安排", "body": "请在校内完成面交。", "scope": "campus"}

    def publish(self, user, data=None, client=None):
        client = client or self.client
        client.force_login(user)
        return client.post(self.url, {**self.valid, **(data or {})})

    def audit_events(self):
        return list(AuditEvent.objects.filter(action__startswith="notice.").values_list("action", "target", "before", "after", "actor_id"))

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/login/?next={self.url}")

    def test_member_gets_403_on_get_and_post(self):
        member = make_user("member", Role.MEMBER, "A")

        self.assertEqual(self.publish(member).status_code, 403)
        self.client.force_login(member)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(Notice.objects.count(), 0)

    def test_auditor_cannot_publish(self):
        auditor = make_user("auditor", Role.AUDITOR, "A")

        self.assertEqual(self.publish(auditor).status_code, 403)
        self.assertEqual(Notice.objects.count(), 0)
        self.assertEqual(self.audit_events(), [])

    def test_admin_without_campus_cannot_publish(self):
        rootless = make_user("rootless_admin", Role.ADMIN, "")

        self.assertEqual(self.publish(rootless).status_code, 403)
        self.assertEqual(Notice.objects.count(), 0)

    def test_admin_sees_form_with_scope_choice_and_own_campus(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'name="scope"')
        self.assertContains(response, "A")
        self.assertNotContains(response, 'name="campus"')
        self.assertNotContains(response, 'name="author"')

    def test_admin_publishes_campus_notice_with_audit_trail(self):
        response = self.publish(self.admin)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("notice:notice-list"))
        notice = Notice.objects.get()
        self.assertEqual(notice.campus, "A")
        self.assertEqual(notice.author, self.admin)
        self.assertEqual(notice.status, Notice.Status.PUBLISHED)
        self.assertEqual(self.audit_events(), [("notice.publish", f"notice:{notice.pk}", "campus", "published", self.admin.pk)])

    def test_platform_publication_requires_superuser(self):
        self.assertEqual(self.publish(self.admin, {"scope": "platform"}).status_code, 403)
        self.assertFalse(Notice.objects.exists())
        root = User.objects.create_superuser(username="root")
        self.assertEqual(self.publish(root, {"scope": "platform"}).status_code, 302)
        self.assertEqual(Notice.objects.get().campus, "")

    def test_campus_cannot_be_forged_in_request(self):
        self.assertEqual(self.publish(self.admin, {"campus": "B", "author": "99", "status": "withdrawn"}).status_code, 302)
        notice = Notice.objects.get()
        self.assertEqual(notice.campus, "A")
        self.assertEqual(notice.author, self.admin)
        self.assertEqual(notice.status, Notice.Status.PUBLISHED)

    def test_invalid_input_is_rejected_without_writing(self):
        cases = {
            "title-empty": {"title": ""},
            "title-too-long": {"title": "t" * 121},
            "body-empty": {"body": ""},
            "body-too-long": {"body": "b" * 4001},
            "scope-invalid": {"scope": "everywhere"},
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                response = self.publish(self.admin, data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "errorlist")
        self.assertEqual(Notice.objects.count(), 0)
        self.assertEqual(self.audit_events(), [])

    def test_post_without_csrf_token_is_rejected(self):
        client = Client(enforce_csrf_checks=True)

        self.assertEqual(self.publish(self.admin, client=client).status_code, 403)
        self.assertEqual(Notice.objects.count(), 0)


class NoticeStateTests(TestCase):
    def setUp(self):
        self.admin_a = make_user("admin_a", Role.ADMIN, "A")
        self.admin_b = make_user("admin_b", Role.ADMIN, "B")
        self.campus_notice = make_notice(self.admin_a, "A 校区公告", campus="A")
        self.platform_by_a = make_notice(self.admin_a, "全平台公告（A）", campus="")
        self.manage_url = reverse("notice:notice-manage")

    def withdraw(self, user, notice):
        self.client.force_login(user)
        return self.client.post(reverse("notice:notice-withdraw", args=[notice.pk]))

    def audit_actions(self):
        return list(AuditEvent.objects.filter(action__startswith="notice.").order_by("id").values_list("action", "before", "after"))

    def test_author_withdraws_and_restores_campus_notice(self):
        response = self.withdraw(self.admin_a, self.campus_notice)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.manage_url)
        self.campus_notice.refresh_from_db()
        self.assertEqual(self.campus_notice.status, Notice.Status.WITHDRAWN)
        self.assertEqual(self.client.get(reverse("notice:notice-detail", args=[self.campus_notice.pk])).status_code, 200)

        self.assertEqual(self.client.post(reverse("notice:notice-restore", args=[self.campus_notice.pk])).status_code, 302)
        self.campus_notice.refresh_from_db()
        self.assertEqual(self.campus_notice.status, Notice.Status.PUBLISHED)
        self.assertEqual(self.audit_actions(), [("notice.withdraw", "published", "withdrawn"), ("notice.restore", "withdrawn", "published")])

    def test_other_campus_admin_cannot_withdraw_foreign_campus_notice(self):
        self.assertEqual(self.withdraw(self.admin_b, self.campus_notice).status_code, 403)
        self.campus_notice.refresh_from_db()
        self.assertEqual(self.campus_notice.status, Notice.Status.PUBLISHED)
        self.assertEqual(self.audit_actions(), [])

    def test_platform_wide_notice_requires_platform_admin_even_for_old_author(self):
        self.assertEqual(self.withdraw(self.admin_b, self.platform_by_a).status_code, 403)
        self.assertEqual(self.withdraw(self.admin_a, self.platform_by_a).status_code, 403)
        root = User.objects.create_superuser(username="root")
        self.assertEqual(self.withdraw(root, self.platform_by_a).status_code, 302)
        self.platform_by_a.refresh_from_db()
        self.assertEqual(self.platform_by_a.status, Notice.Status.WITHDRAWN)

    def test_member_and_auditor_cannot_change_state(self):
        for user in (make_user("member", Role.MEMBER, "A"), make_user("auditor", Role.AUDITOR, "A")):
            with self.subTest(user=user.username):
                self.assertEqual(self.withdraw(user, self.campus_notice).status_code, 403)
        self.campus_notice.refresh_from_db()
        self.assertEqual(self.campus_notice.status, Notice.Status.PUBLISHED)

    def test_get_is_not_allowed_and_repeat_is_idempotent(self):
        self.client.force_login(self.admin_a)
        url = reverse("notice:notice-withdraw", args=[self.campus_notice.pk])

        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(AuditEvent.objects.filter(action="notice.withdraw").count(), 1)

    def test_missing_notice_is_404(self):
        self.client.force_login(self.admin_a)
        self.assertEqual(self.client.post(reverse("notice:notice-withdraw", args=[999999])).status_code, 404)


class NoticeManagePageTests(TestCase):
    def setUp(self):
        self.admin_a = make_user("admin_a", Role.ADMIN, "A")
        self.admin_b = make_user("admin_b", Role.ADMIN, "B")
        self.own = make_notice(self.admin_a, "A 校区公告", campus="A")
        self.withdrawn = make_notice(self.admin_a, "已撤回", campus="A", status=Notice.Status.WITHDRAWN)
        self.foreign_platform = make_notice(self.admin_b, "别人的全平台公告", campus="")
        self.foreign_campus = make_notice(self.admin_b, "B 校区公告", campus="B")
        self.url = reverse("notice:notice-manage")

    def test_admin_sees_own_scope_including_withdrawn_and_buttons_only_where_allowed(self):
        self.client.force_login(self.admin_a)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        titles = [notice.title for notice in response.context["notices"]]
        self.assertIn("A 校区公告", titles)
        self.assertIn("已撤回", titles)
        self.assertIn("别人的全平台公告", titles)
        self.assertNotIn("B 校区公告", titles)
        self.assertContains(response, reverse("notice:notice-withdraw", args=[self.own.pk]))
        self.assertContains(response, reverse("notice:notice-restore", args=[self.withdrawn.pk]))
        self.assertNotContains(response, reverse("notice:notice-withdraw", args=[self.foreign_platform.pk]))

    def test_member_gets_403_and_anonymous_is_redirected(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(make_user("member", Role.MEMBER, "A"))
        self.assertEqual(self.client.get(self.url).status_code, 403)


    def test_edit_is_scoped_and_does_not_change_author_or_visibility(self):
        self.client.force_login(self.admin_a)
        payload = {"title": "新标题", "body": "更新", "campus": "", "author": self.admin_b.pk}
        for item in (self.foreign_campus, self.foreign_platform):
            url = reverse("notice:notice-edit", args=[item.pk])
            self.assertEqual(self.client.post(url, payload).status_code, 404)
        url = reverse("notice:notice-edit", args=[self.withdrawn.pk])
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.withdrawn.refresh_from_db()
        self.assertEqual(self.withdrawn.title, "新标题")
        self.assertEqual(self.withdrawn.campus, "A")
        self.assertEqual(self.withdrawn.author, self.admin_a)
        self.assertEqual(self.withdrawn.status, Notice.Status.WITHDRAWN)
        self.assertEqual(AuditEvent.objects.filter(action="notice.edit").count(), 1)

"""内容安全策略（SR-15 / TC-15）与错误页模板的测试。"""
import re
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.views.csrf import csrf_failure
from django.views.defaults import page_not_found, permission_denied, server_error

from catalog.models import Product

User = get_user_model()

# 内联脚本、内联样式块、style 属性——在 default-src 'self' 下都会被浏览器拦截。
INLINE_HTML = re.compile(rb"<script(?![^>]*\bsrc=)[^>]*>|<style[^>]*>|\sstyle=", re.I)


class ContentSecurityPolicyTests(TestCase):
    def setUp(self):
        seller = User.objects.create_user(username="seller_a", password="test-pass-123")
        self.product = Product.objects.create(
            seller=seller, title="机械键盘", price="30.00", condition="new"
        )
        self.client.force_login(User.objects.create_user(username="buyer_a", password="test-pass-123"))

    def page_urls(self):
        return [
            reverse("catalog:product-list"),
            reverse("catalog:product-create"),
            reverse("catalog:product-detail", args=[self.product.pk]),
            reverse("catalog:order-page", args=[uuid.uuid4()]),
        ]

    def test_pages_send_csp_header(self):
        responses = [self.client.get(url) for url in self.page_urls()]
        responses.append(Client().get(reverse("accounts:login")))  # 登录页用匿名身份访问
        for response in responses:
            with self.subTest(url=response.request["PATH_INFO"]):
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Security-Policy"], settings.CONTENT_SECURITY_POLICY)
                self.assertIn("default-src 'self'", response["Content-Security-Policy"])

    def test_api_response_sends_csp_header(self):
        response = self.client.get(reverse("orders:order_detail", args=[uuid.uuid4()]))

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response["Content-Security-Policy"], settings.CONTENT_SECURITY_POLICY)

    def test_pages_have_no_inline_scripts_or_styles(self):
        responses = [self.client.get(url) for url in self.page_urls()]
        responses.append(Client().get(reverse("accounts:login")))
        responses.append(self.client.get("/no-such-page/"))  # 404 页同样适用
        for response in responses:
            with self.subTest(url=response.request["PATH_INFO"]):
                self.assertIsNone(
                    INLINE_HTML.search(response.content),
                    response.content[:300],
                )

    def test_csrf_failure_page_is_project_template_with_csp_header(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(reverse("accounts:login"), {"username": "x", "password": "y"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["Content-Security-Policy"], settings.CONTENT_SECURITY_POLICY)
        self.assertContains(response, "请求被拒绝", status_code=403)
        self.assertNotIn(b"More information is available", response.content)  # 框架调试说明不再出现
        self.assertIsNone(INLINE_HTML.search(response.content))


class ErrorPageTemplateTests(TestCase):
    def test_404_uses_project_template(self):
        response = self.client.get("/no-such-page/")

        self.assertContains(response, "页面不存在", status_code=404)

    def test_403_permission_denied_template(self):
        response = permission_denied(RequestFactory().get("/"), None)

        self.assertContains(response, "没有权限访问", status_code=403)
        self.assertIsNone(INLINE_HTML.search(response.content))

    def test_403_csrf_template_hides_reason_details(self):
        response = csrf_failure(RequestFactory().post("/"), reason="secret diagnostic detail")

        self.assertContains(response, "请求被拒绝", status_code=403)
        self.assertNotIn(b"secret diagnostic detail", response.content)

    def test_500_template(self):
        response = server_error(RequestFactory().get("/"))

        self.assertContains(response, "服务暂时不可用", status_code=500)
        self.assertIsNone(INLINE_HTML.search(response.content))

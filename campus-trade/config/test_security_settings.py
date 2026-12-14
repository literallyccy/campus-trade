"""生产安全配置（SR-20 / TC-20）的测试：按环境变量重新加载设置模块。"""
import importlib
import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

import config.settings as settings_module

# 满足 check --deploy 对密钥强度的要求（不少于 50 位、至少 5 种不同字符）。
STRONG_KEY = 's3cr3t-key-' + 'abcdefghijklmnopqrstuvwxyz' * 2

PRODUCTION_ENV = {
    'DJANGO_ENV': 'production',
    'DJANGO_DEBUG': 'False',
    'DJANGO_SECRET_KEY': STRONG_KEY,
    'DJANGO_ALLOWED_HOSTS': '127.0.0.1,localhost',
    'DJANGO_BEHIND_PROXY': '1',
    'PAYMENT_GATEWAY_SECRET': 'prod-gateway-' + 'g' * 40,
}
DEVELOPMENT_ENV = {
    'DJANGO_ENV': 'development',
    'DJANGO_DEBUG': 'True',
    'DJANGO_SECRET_KEY': 'dev-only-change-me',
}

DEPLOY_SETTINGS = [
    'SECRET_KEY',
    'DEBUG',
    'SECURE_SSL_REDIRECT',
    'SESSION_COOKIE_SECURE',
    'CSRF_COOKIE_SECURE',
    'SECURE_HSTS_SECONDS',
    'SECURE_HSTS_INCLUDE_SUBDOMAINS',
    'SECURE_HSTS_PRELOAD',
    'SECURE_PROXY_SSL_HEADER',
    'SECURE_CONTENT_TYPE_NOSNIFF',
    'SECURE_REFERRER_POLICY',
    'X_FRAME_OPTIONS',
    'SESSION_COOKIE_HTTPONLY',
    'CSRF_COOKIE_HTTPONLY',
]


def load_settings(env):
    """在给定环境变量下重新加载设置模块（.env 不会覆盖已存在的环境变量）。"""
    with mock.patch.dict(os.environ, env, clear=True), mock.patch("dotenv.load_dotenv"):
        return importlib.reload(settings_module)


class SecuritySettingsTests(SimpleTestCase):
    def tearDown(self):
        # 恢复为当前进程环境下的设置，避免影响其他测试。
        importlib.reload(settings_module)

    def test_production_environment_enables_all_deploy_settings(self):
        production = load_settings(PRODUCTION_ENV)

        self.assertFalse(production.DEBUG)
        self.assertTrue(production.SECURE_SSL_REDIRECT)
        self.assertTrue(production.SESSION_COOKIE_SECURE)
        self.assertTrue(production.CSRF_COOKIE_SECURE)
        self.assertTrue(production.SESSION_COOKIE_HTTPONLY)
        self.assertTrue(production.CSRF_COOKIE_HTTPONLY)
        self.assertEqual(production.SECURE_HSTS_SECONDS, 31536000)
        self.assertTrue(production.SECURE_HSTS_INCLUDE_SUBDOMAINS)
        self.assertTrue(production.SECURE_HSTS_PRELOAD)
        self.assertEqual(production.SECURE_PROXY_SSL_HEADER, ('HTTP_X_FORWARDED_PROTO', 'https'))
        self.assertEqual(production.SECURE_REFERRER_POLICY, 'same-origin')
        self.assertEqual(production.X_FRAME_OPTIONS, 'DENY')

    def test_production_settings_pass_check_deploy_without_warnings(self):
        production = load_settings(PRODUCTION_ENV)
        values = {name: getattr(production, name) for name in DEPLOY_SETTINGS}

        with override_settings(**values):
            # fail_level 设为 WARNING：任何安全警告都视为失败（默认只对 ERROR 失败，会漏掉警告）。
            out = StringIO()
            call_command('check', deploy=True, fail_level='WARNING', stdout=out)

        self.assertIn('no issues', out.getvalue())

    def test_development_environment_allows_http_login(self):
        development = load_settings(DEVELOPMENT_ENV)

        self.assertTrue(development.DEBUG)
        self.assertFalse(development.SECURE_SSL_REDIRECT)
        self.assertFalse(development.SESSION_COOKIE_SECURE)
        self.assertFalse(development.CSRF_COOKIE_SECURE)
        self.assertEqual(development.SECURE_HSTS_SECONDS, 0)
        self.assertIsNone(development.SECURE_PROXY_SSL_HEADER)
        self.assertTrue(development.SESSION_COOKIE_HTTPONLY)

    def test_production_with_debug_fails_fast(self):
        with self.assertRaises(RuntimeError):
            load_settings({**PRODUCTION_ENV, 'DJANGO_DEBUG': 'True'})

    def test_production_without_proxy_does_not_trust_forwarded_header(self):
        env = {name: value for name, value in PRODUCTION_ENV.items() if name != 'DJANGO_BEHIND_PROXY'}

        production = load_settings(env)

        self.assertIsNone(production.SECURE_PROXY_SSL_HEADER)

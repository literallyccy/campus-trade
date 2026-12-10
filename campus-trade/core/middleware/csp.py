"""内容安全策略中间件（SR-15 / T-04）。

为每个响应加上 Content-Security-Policy 头，默认只允许加载同源资源，
浏览器因此不会执行注入到页面中的内联脚本，即使模板转义被绕过也多一道防线。

策略文本来自 settings.CONTENT_SECURITY_POLICY，便于按环境调整；
视图若已自行设置该头，则此处不覆盖。
"""

from django.conf import settings


class ContentSecurityPolicyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", settings.CONTENT_SECURITY_POLICY)
        return response

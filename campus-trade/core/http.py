import json
from functools import wraps

from django.http import JsonResponse


def forbidden():
    return JsonResponse({'error': 'forbidden'}, status=403)


def api(view):
    """供同源会话 API 使用，写请求仍由 Django 校验 CSRF。"""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'unauthorized'}, status=401)
        if request.method == 'POST':
            try:
                data = json.loads(request.body or b'{}') if request.content_type == 'application/json' else request.POST
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                return JsonResponse({'error': 'invalid_request'}, status=400)
            request.data = data
        return view(request, *args, **kwargs)
    return wrapped

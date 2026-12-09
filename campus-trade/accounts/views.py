from django.contrib.auth import views as auth_views


class LoginView(auth_views.LoginView):
    """登录页：复用 Django 内置认证流程。

    - 口令校验、会话写入、next 参数的开放重定向防护均由框架提供；
    - 失败提示由内置表单统一给出，不区分"账号不存在"与"密码错误"，避免账号枚举。
    SEC: T-09 SR-01 —— 登录失败锁定（5 次/10 分钟）为后续任务，接入点为本视图的 form_valid 前置检查。
    """

    template_name = "login.html"
    redirect_authenticated_user = True

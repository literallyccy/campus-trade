# 应用镜像：Django + Gunicorn，以非 root 用户运行。
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 构建时可指定 PyPI 镜像源：--build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_INDEX_URL=https://pypi.org/simple
COPY requirements.txt .
RUN pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" -r requirements.txt

# .dockerignore 保证 .env*、虚拟环境、证书等不会进入镜像。
COPY . .

# 非 root 运行；staticfiles 目录由该用户在启动时写入（collectstatic）。
RUN useradd --create-home --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/staticfiles /app/media \
    && chown -R appuser:appuser /app/staticfiles /app/media
USER appuser

EXPOSE 8000

# 入口：先收集静态文件，再执行 CMD（gunicorn）。
ENTRYPOINT ["python", "/app/deploy/entrypoint.py"]
# --forwarded-allow-ips "*" 仅在 8000 端口只对容器网络开放时安全（见部署手册）。
CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "3", \
     "--timeout", "60", \
     "--limit-request-line", "4094", \
     "--access-logfile", "-", \
     "--error-logfile", "-", \
     "--forwarded-allow-ips", "*"]

# 健康检查模拟 Nginx 的转发方式带上 X-Forwarded-Proto，否则会被 HTTPS 重定向（301）而判为失败。
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; req=urllib.request.Request('http://127.0.0.1:8000/health/', headers={'X-Forwarded-Proto': 'https'}); sys.exit(0 if urllib.request.urlopen(req, timeout=4).status == 200 else 1)"

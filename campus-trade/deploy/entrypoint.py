"""容器入口：收集静态文件后启动 CMD（通常为 gunicorn）。

用 Python 而不是 shell 脚本，避免 Windows 行尾（CRLF）导致容器内无法执行。
os.execvp 让 gunicorn 接管当前进程（成为 PID 1），以正确接收停止信号。
"""
import os
import subprocess
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

if sys.argv[1:2] == ['gunicorn']:
    subprocess.run([sys.executable, 'manage.py', 'migrate', '--noinput'], check=True)

subprocess.run([sys.executable, "manage.py", "collectstatic", "--noinput"], check=True)

if len(sys.argv) < 2:
    sys.exit("entrypoint: 缺少启动命令")
os.execvp(sys.argv[1], sys.argv[1:])

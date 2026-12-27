# D 独立验收环境

执行命令从应用目录开始。按 [项目启动说明](../README.md) 安装锁定依赖，并使用与正式数据分离的 PostgreSQL 16 实例。当前连接所用角色需要在该隔离实例创建和删除测试库。不要将生产配置文件复制到测试目录。

```sh
python -m pip install pytest==9.2.0 pytest-django==4.14.0 bandit==1.9.4
python manage.py test --noinput -v 2
python -m pytest -vv -s --ds=config.settings orders/test_settlement_acceptance.py
python -m pytest -vv -s --ds=config.settings orders/test_order_access_acceptance.py
python manage.py check --deploy --fail-level WARNING
```

最后一条命令在隔离的生产形态配置下运行。按生产配置模板准备端口、主机和其他变量，独立生成进程内密钥。开发形态运行前四条命令。50 并发用例需要 PostgreSQL 允许至少 51 个测试连接，避免与同一测试库上的其他运行重叠。

pytest 是独立专项的可选执行器。仓库原有 Django 套件仍可发现新用例，不要求给部署镜像安装 pytest。输出中的会话信息始终脱敏。

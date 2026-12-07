# 校园二手担保交易平台

《安全开发模型及安全编程》课程小组项目。项目围绕校园二手交易中的下单、资金冻结和订单结算展开，重点关注交易权限、支付回调验签，以及重复请求和并发操作下的资金一致性。

## 当前进度

初始版本提供 Django 工程、PostgreSQL 开发环境和健康检查页。账户和订单模块已预留目录。12 月 14 日中期交流将展示项目题目、需求分析、设计和编码测试的阶段性成果。各项交付见[中期任务书](docs/中期任务书.md)。

## 从哪里开始

| 要做的事 | 入口 |
| --- | --- |
| 查看项目范围和安全要求 | [项目章程](docs/02-项目章程.md) · [安全需求清单](docs/03-安全需求清单.md) |
| 确认个人交付 | [四人分工总表](docs/05-四人分工总表.md) · [成员任务单](docs/分工/) |
| 查看设计材料 | [UML 源文件](docs/uml/) · [威胁建模工作表](docs/04-威胁建模工作表-初稿.md) |
| 上传文档、代码或测试 | [Git 协作说明](docs/Git协作说明.md) |

## 本地启动

准备 Python 3.10 或更高的 Django 5.2 兼容版本，以及带 Compose 的 Docker。以下命令适用于 macOS/Linux，从克隆后的仓库根目录执行。第一行进入含有 manage.py 的工程子目录。

```sh
cd campus-trade
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
docker compose up -d --wait db
python manage.py migrate
python manage.py runserver
```

打开 [本地健康检查页](http://127.0.0.1:8000/health/)。页面同时显示 `Django: OK` 和 `PostgreSQL: OK` 即表示应用能够连接数据库。默认端口被占用时，运行 `python manage.py runserver 8010`，然后打开 [8010 端口的健康检查页](http://127.0.0.1:8010/health/)。如果数据库检查失败，在工程子目录运行 `docker compose ps` 和 `docker compose logs db` 查看状态。

.env.example 中的示例值仅供本机开发。个人配置保存在 .env 中。结束开发时按 Ctrl+C 停止 Django，再执行 `docker compose stop db` 停止数据库。

# 校园二手担保交易平台

《安全开发模型及安全编程》课程小组项目。项目围绕校园二手交易中的下单、资金冻结和订单结算展开，重点关注交易权限、支付回调验签，以及重复请求和并发操作下的资金一致性。

## 当前进度

交易后端支持下单冻结、支付确认、物流发货、手动及自动收货、争议复核、退款与模拟充值。账户模块提供注册、改密、角色授权和审计查询。新增功能按后端接口交付，网页对接进度以实际页面为准。参见[交易规则与接口约定](docs/交易规则与接口约定.md)。

## 从哪里开始

| 要做的事 | 入口 |
| --- | --- |
| 查看项目范围和安全要求 | [项目章程](docs/02-项目章程.md) · [安全需求清单](docs/03-安全需求清单.md) |
| 确认个人交付 | [四人分工总表](docs/05-四人分工总表.md) · [成员任务单](docs/分工/) |
| 查看设计材料 | [UML 源文件](docs/uml/) · [威胁建模工作表](docs/04-威胁建模工作表-初稿.md) |
| 上传文档、代码或测试 | [Git 协作说明](docs/Git协作说明.md) |

## 本地启动

准备 Python 3.10 或更高的 Django 5.2 兼容版本，以及带 Compose 的 Docker。从克隆后的仓库根目录（能看到 README.md 和 docs 的目录）打开终端，按自己的系统执行。

### macOS / Linux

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

### Windows（PowerShell）

先启动 Docker Desktop，等引擎就绪。在 PowerShell 中运行以下命令。这里直接使用虚拟环境的 Python，无需激活脚本。

```powershell
cd .\campus-trade
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --wait db
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

如果系统提示找不到 `py`，且 `python --version` 能显示已安装的 Python 3 版本，可改用 `python -m venv .venv` 创建虚拟环境。如果 `python` 指向 MSYS2 等非标准构建而创建失败，请改用标准 CPython 的完整路径，例如 `C:\Python313\python.exe -m venv .venv`。

超时任务使用单独的后台进程。在第二个终端进入同一个含 `manage.py` 的目录，激活虚拟环境，然后运行 `python manage.py expire_orders --watch`。进程每 5 秒检查一次；重启后会补扫未支付到期、发货满 7 天和争议超时三种情况。旧订单缺少可靠发货时间时跳过自动收货。单次补扫使用 `python manage.py expire_orders`。本轮升级需先运行 `python manage.py migrate`。旧登录会话可能需要重新登录。

打开 [本地健康检查页](http://127.0.0.1:8000/health/)。页面同时显示 `Django: OK` 和 `PostgreSQL: OK` 即表示应用能够连接数据库。默认端口被占用时，运行 `python manage.py runserver 8010`，然后打开 [8010 端口的健康检查页](http://127.0.0.1:8010/health/)。如果数据库检查失败，在工程子目录运行 `docker compose ps` 和 `docker compose logs db` 查看状态。

首页 http://127.0.0.1:8000/ 显示在售商品列表（无需登录），支持按标题和描述搜索关键词；登录后可在 http://127.0.0.1:8000/products/new/ 发布商品。点击列表中的商品可进入商品详情页下单（下单调用 `/api/orders/`，成功后跳转到订单详情页 `/orders/<订单号>/`；买家需要先用 `python manage.py init_balance <用户名> 100.00` 初始化余额）。登录页在 [http://127.0.0.1:8000/login/](http://127.0.0.1:8000/login/)。登录需要一个可用的账号，可以先用 `python manage.py createsuperuser` 临时创建，或使用测试同学提供的测试账号。

.env.example 中的示例值仅供本机开发。个人配置保存在 .env 中。结束开发时按 Ctrl+C 停止 Django，再执行 `docker compose stop db` 停止数据库。

### 拉取不到 PostgreSQL 镜像时

`docker compose up` 需要本机有 `postgres:16-alpine` 镜像。如果提示连接 `registry-1.docker.io` 失败，可以从镜像加速站拉取同一份官方镜像后再打上标签：

```sh
docker pull docker.m.daocloud.io/library/postgres:16-alpine
docker tag docker.m.daocloud.io/library/postgres:16-alpine postgres:16-alpine
```

也可以在 Docker Desktop 的 Settings → Docker Engine 中加入 `"registry-mirrors": ["https://docker.m.daocloud.io"]` 后重启，之后 `docker compose up` 会直接通过加速站拉取。

### 安全响应头

所有页面都带 `Content-Security-Policy: default-src 'self'`（安全需求 SR-15），只允许加载本站资源。因此页面中不要写内联脚本或内联样式：脚本放在应用目录的 `static/` 下并用 `{% static %}` 引用，样式放到外部 CSS 文件。权限不足、请求被拒绝和页面不存在时使用项目自己的 `templates/403*.html`、`404.html`、`500.html`；开发模式（`DJANGO_DEBUG=True`）下的 404 仍由 Django 调试页显示。

### 部署

生产环境使用 Docker Compose 运行 Nginx（HTTPS）、Gunicorn、PostgreSQL 与超时解冻进程 expiry，步骤、配置清单、验证、备份、回滚与密钥轮换见[部署手册](docs/部署手册.md)。生产配置模板为 `campus-trade/.env.production.example`，复制为 `.env.production` 填写后使用；该文件与证书私钥均不会进入仓库。

### 创建样例商品（订单联调用）

商品模型在 `campus-trade/catalog/models.py` 的 `Product`。订单下单时服务端按商品 ID 读取这里的 `price` 与 `seller`，请求体里的金额会被忽略。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | 自增整数 | 主键，即接口里的 `product_id` |
| `seller` | 外键 → 用户 | 卖家；有商品时不能删除该用户 |
| `title` | 字符串，≤100 | 标题 |
| `description` | 文本，≤2000，可为空 | 描述；按原文保存，页面渲染时自动转义 |
| `price` | Decimal(10, 2)，必须 > 0 | 挂牌价，订单金额的唯一来源 |
| `condition` | `new` / `like_new` / `light_wear` / `heavy_wear` / `damaged` | 成色 |
| `status` | `on_sale`（在售，默认）/ `delisted`（已下架） | 列表与下单只接受在售商品 |
| `created_at`、`updated_at` | 时间 | 发布时间、更新时间 |

完成 `migrate` 后，在工程目录创建一件样例商品（默认 30.00 元）。卖家账号需已存在；本机还没有测试账号时可加 `--create-seller`，它会创建一个不可登录、没有任何角色的普通用户。

```powershell
.\.venv\Scripts\python.exe manage.py create_sample_product --seller seller_a --create-seller
```

按商品 ID 取卖家与挂牌价：`Product.objects.get(pk=<商品ID>)`，读取 `.price` 与 `.seller`。

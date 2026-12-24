# 功能需求实现与验收记录

集成基线为 main 的 09df281，加本地期末联调改动。34 项功能均有实现。下表按主要验证方式标注，自动化指隔离 PostgreSQL 测试，网页指本地 Chrome 实际操作。D 的独立复核、性能指标和线上调度验收单独记录。

| 编号 | 功能 | 负责人 | 本地验证 | 核对内容与证据文件 |
|---|---|---|---|---|
| FR-01 | 注册（用户名唯一、密码策略） | A | 网页＋自动化 | 登录页进入注册，校验用户名和密码，创建零余额账户 / accounts/test_user_pages.py |
| FR-02 | 登录 | A | 网页＋自动化 | 登录跳回集市 / accounts/tests.py |
| FR-03 | 登出与会话失效 | A | 网页＋自动化 | 退出和改密后旧会话失效 / accounts/test_security.py |
| FR-04 | 登录失败锁定（5 次 / 10 分钟 / 429） | A | 自动化 | 连续失败锁定、恢复 / accounts/test_security.py |
| FR-05 | 登录失败提示不区分原因 | A | 自动化 | 错误口令与未知用户统一提示 / accounts/tests.py |
| FR-06 | 角色定义与分配 | A | 自动化 | 超级用户分配角色与校区 / accounts/test_security.py |
| ⭐ FR-07 | 订单对象级权限 | A | 网页＋自动化 | 交易双方可看订单，无关用户看不到数据 / orders/test_order_ui.py |
| FR-08 | 角色判定在服务端 | A | 网页＋自动化 | 服务端重查角色和校园范围 / accounts/test_district.py |
| FR-09 | 仲裁双人复核 | A | 网页＋自动化 | 同人重复投票、不同人复核 / orders/test_core.py |
| FR-10 | 争议期间冻结放款 | A | 网页＋自动化 | 争议中无确认收货操作，停止自动放款 / orders/test_order_ui.py |
| FR-11 | 校区/学院分区 | C | 网页＋自动化 | 按校区筛选商品、学院归属维护 / catalog/test_campus.py |
| FR-12 | 管理员辖区 | C | 网页＋自动化 | 辖区总览、学院和成员管理，拒绝跨区 / accounts/test_district.py |
| FR-13 | 平台公告 | C | 网页＋自动化 | 公告发布、编辑、撤回、恢复及分区隔离 / notice/tests.py |
| FR-14 | 订单留言 | C | 网页＋自动化 | 买卖双方读写，第三人与订单不存在统一 403 / notes/tests.py |
| FR-15 | 发起争议 | A | 网页＋自动化 | 发起争议、双方举证、附件权限、首票后停止举证 / orders/test_order_ui.py、orders/test_evidence.py |
| FR-16 | 仲裁投票 | A | 网页＋自动化 | 核对轮次和材料总数，要求裁决理由，排除当事人 / core/test_staff_pages.py、orders/test_evidence.py |
| FR-17 | 裁决执行（放款/退款） | A | 网页＋自动化 | 退款和放款 / orders/test_core.py |
| FR-18 | 超时案件人工处理 | A | 网页＋自动化 | 超时或分歧转人工，超级用户重开，旧票失效 / core/test_staff_pages.py、orders/test_core.py |
| FR-19 | 商品发布/编辑/下架/恢复 | C | 网页＋自动化 | 三图上传、移除补位、保存、撤回、恢复 / catalog/test_editor.py、catalog/test_edit.py |
| FR-20 | 浏览与搜索 | C | 网页＋自动化 | 搜索、分类、校区与分页 / catalog/test_campus.py |
| ⭐ FR-21 | 价格确认与商品快照 | A | 网页＋自动化 | 拦截旧版本，忽略自报价格，保留下单时资料 / orders/tests_ordering.py、orders/test_snapshots.py |
| ⭐ FR-22 | 下单冻结（available→frozen） | A | 网页＋自动化 | 冻结和解冻流水、按单号查账 / orders/test_core.py、accounts/test_ledger.py |
| ⭐ FR-23 | 余额不足拒绝下单 | A | 自动化 | 余额不足时拒绝并保持资金不变 / orders/tests_ordering.py |
| ⭐ FR-24 | 账户充值（模拟网关） | A | 网页＋自动化 | 创建充值单、确认、历史记录、重复通知不重复入账 / accounts/test_user_pages.py |
| ⭐ FR-25 | 回调验签 | A | 自动化 | 验签、时间窗、金额校验 / orders/tests.py |
| ⭐ FR-26 | 回调幂等 | A | 自动化 | 同一回调只生效一次 / orders/tests.py |
| ⭐ FR-27 | 卖家发货 | A | 网页＋自动化 | 物流单号、实际发货时间 / orders/test_order_ui.py |
| ⭐ FR-28 | 确认收货与放款 | A | 网页＋自动化 | 买家确认收货，卖家余额增加 / orders/test_order_ui.py |
| ⭐ FR-29 | 并发确认收货只放款一次 | A | 自动化 | 并发结算与定时收货竞争 / orders/test_core.py、orders/test_midterm_integration.py |
| FR-30 | 发货满 7 天自动确认收货 | A | 自动化 | 发货满七天补扫，争议中跳过 / orders/test_core.py |
| FR-31 | 待支付 15 分钟超时取消 | A | 自动化 | 待支付满十五分钟取消 / orders/test_core.py |
| FR-32 | 下单频控（60s 最多 10 次） | A | 自动化 | 下单频率限制 / orders/test_core.py |
| FR-33 | 审计日志 | A | 网页＋自动化 | 按订单号、操作和用户筛选审计，禁止改删 / core/test_staff_pages.py、accounts/test_security.py |
| ⭐ FR-34 | 订单 UUID 防枚举 | A | 网页＋自动化 | 订单 UUID、非法编号与越权响应 / orders/test_core.py |

## 关联验收

站内通知配合订单、充值、留言、仲裁各项功能验收，沿用原有需求编号。按本人收件箱筛选分类与未读，检查消息只发给相应当事人，打开通知能跳到对应业务页，全部已读不影响对方。步骤见[网页验收](网页验收.md)。

## 复验条件

- 在含 manage.py 的目录启动 PostgreSQL，运行 `python manage.py migrate`、`python manage.py test`。用独立开发库进行浏览器验收。
- 仅本地演示启用 `ENABLE_DEMO_GATEWAY=True`，生产模式下不能自助付款或充值。模拟资金没有真实支付能力。
- 定时任务由 `python manage.py expire_orders --watch` 驱动。自动化测试覆盖边界和状态，不代表在云端持续运行了七天。
- 仲裁分歧可在网页转人工，超时转人工另有定时任务测试。退款在浏览器验证，仲裁放款另由服务测试覆盖。
- 订单详情 API 对无权和不存在的订单统一返回 403 和同一 JSON。订单留言页面返回相同的 HTML 403。

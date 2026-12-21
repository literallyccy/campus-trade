# FR 实现状态表（对照 SRS FR-01 ~ FR-34）

**基线**：main@da55352（2026-12-14）
**统计口径**：以代码与自动化测试为准；“已验证”= 有代码且自动化测试通过；“已有代码待测”= 有代码但自动化测试未覆盖；“仅有后端”= 只有接口没有页面；“未实现”= 无对应代码；“待确认”= 依赖老师/组长口径。
**更新**：2026-12-17 · B

> 任务清单要求优先交付的项：**FR-07、FR-21 ~ FR-29、FR-34**（表中标 ⭐）。

## 一、状态汇总

| 状态 | 条数 |
|---|---|
| 已验证 | 15 |
| 已有代码待测 | 6 |
| 仅有后端 | 0 |
| 未实现 | 13 |
| 待确认 | 0 |
| **合计** | **34** |

## 二、逐项状态

| FR | 功能 | 状态 | 负责人 | 模块 | 证据位置（代码 / 测试） |
|---|---|---|---|---|---|
| FR-01 | 注册（用户名唯一、密码策略） | 未实现 | A | accounts | `accounts/urls.py` 无注册路由 |
| FR-02 | 登录 | 已验证 | A | accounts | `accounts/views.py::LoginView`；`accounts/tests.py::test_login_success_*` |
| FR-03 | 登出与会话失效 | 已验证 | A | accounts | `accounts/urls.py::logout`；`test_logout_via_post_invalidates_session` |
| FR-04 | 登录失败锁定（5 次 / 10 分钟 / 429） | 已有代码待测 | A | accounts | `accounts/authentication.py::LockingBackend` |
| FR-05 | 登录失败提示不区分原因 | 已验证 | A | accounts | `test_wrong_password_and_unknown_user_get_identical_generic_error` |
| FR-06 | 角色定义与分配 | 未实现 | A | accounts | 无角色字段/角色模型 |
| ⭐ FR-07 | 订单对象级权限 | 已验证 | A | orders | `orders/views.py::order_detail`；`orders/tests.py::test_outsider_gets_403_without_fields` |
| FR-08 | 角色判定在服务端 | 已有代码待测 | A | catalog | `catalog/views.py::ProductCreateView`；`test_request_body_cannot_set_seller_or_status` |
| FR-09 | 仲裁双人复核 | 未实现 | A | orders/arbitration | 仅状态枚举；无投票模型与接口 |
| FR-10 | 争议期间冻结放款 | 未实现 | A | orders | 无发起争议接口 |
| FR-11 | 校区/学院分区 | 未实现 | C | catalog | `Product` 无校区字段 |
| FR-12 | 管理员辖区 | 未实现 | C | accounts/catalog | 无角色与辖区模型 |
| FR-13 | 平台公告 | 未实现 | C | — | 无公告模型/视图 |
| FR-14 | 订单留言 | 未实现 | C | — | 无留言模型/视图 |
| FR-15 | 发起争议 | 未实现 | A | orders | 无接口 |
| FR-16 | 仲裁投票 | 未实现 | A | orders | 无接口 |
| FR-17 | 裁决执行（放款/退款） | 未实现 | A | orders | `refunded` 状态无进入接口 |
| FR-18 | 超时案件人工处理 | 未实现 | A | orders | 无仲裁案件模型 |
| FR-19 | 商品发布/编辑/下架/恢复 | 已有代码待测 | C | catalog | 发布、下架/恢复已实现；编辑未实现；`catalog/tests.py`、`accounts/market.py` |
| FR-20 | 浏览与搜索 | 已验证 | C | catalog | `catalog/views.py::ProductListView`；`catalog/tests.py::test_search_*` |
| ⭐ FR-21 | 价格快照（忽略请求体金额） | 已验证 | A | orders | `orders/services/ordering.py::create_order`；`test_claimed_amount_is_ignored` |
| ⭐ FR-22 | 下单冻结（available→frozen） | 已验证 | A | orders/accounts | `create_order`；`orders/tests_ordering.py::test_create_order_freezes_price_and_returns_201` |
| ⭐ FR-23 | 余额不足拒绝下单 | 已验证 | A | orders | `test_insufficient_balance_returns_400_and_leaves_no_order` |
| ⭐ FR-24 | 账户充值（模拟网关） | 未实现 | A | accounts | 仅测试用 `init_balance`；无充值单/入账接口 |
| ⭐ FR-25 | 回调验签 | 已验证 | A | orders | `orders/services/payment.py::verify_callback`；`orders/tests.py::test_bad_signature_rejected` 等 |
| ⭐ FR-26 | 回调幂等 | 已验证 | A | orders | `payment.py::handle_callback`；`test_replay_same_nonce_processed_once` |
| ⭐ FR-27 | 卖家发货 | 已有代码待测 | A | orders | `orders/views.py::ship_order`、`order_flow.transition` |
| ⭐ FR-28 | 确认收货与放款 | 已验证 | A | orders | `orders/services/settlement.py::settle`；`orders/tests.py::test_settle_moves_frozen_money_to_seller` |
| ⭐ FR-29 | 并发确认收货只放款一次 | 已验证 | A | orders | `orders/test_midterm_integration.py::test_sample_seller_receives_one_payment_under_concurrent_confirmation` |
| FR-30 | 发货满 7 天自动确认收货 | 未实现 | A | orders | 无实际发货时间字段与定时任务 |
| FR-31 | 待支付 15 分钟超时取消 | 已有代码待测 | A | orders | `orders/services/expiry.py::expire_order`；`orders/management/commands/expire_orders.py` |
| FR-32 | 下单频控（60s 最多 10 次） | 已有代码待测 | A | orders | `orders/services/limits.py::submission_retry_after` |
| FR-33 | 审计日志 | 未实现 | A | core | 无 AuditLog 模型；`core/` 仅有 CSP 中间件 |
| ⭐ FR-34 | 订单 UUID 防枚举 | 已验证 | A | orders | `orders/models.py::Order.id`；`test_outsider_gets_403_without_fields` |

## 三、说明

1. “已有代码待测”不是没有实现，而是**自动化测试未覆盖**，D 的独立验收可将其转为“已验证”。
2. 未实现项集中在：角色/组织/公告/仲裁/充值/审计（多数属于后续迭代；对应任务清单 A、C 的未完成项）。
3. 交接/验收口径：**统一 403 `{"error":"forbidden"}`，响应体不含订单字段**；以 `docs/交易规则与接口约定.md` 与 `docs/SRS.md` 附录 C 为准。
4. 每项状态变动请在 `docs/设计修订记录.md` 留痕。

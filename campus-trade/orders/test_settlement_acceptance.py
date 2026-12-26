"""Independent 50-worker settlement acceptance test (TC-10, TC-11)."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase, override_settings

from accounts.ledger import LedgerEntry
from accounts.models import Account
from catalog.models import Product
from core.models import AuditEvent
from orders.models import OrderStatus
from orders.services import gateway
from orders.services.order_flow import IllegalTransition, ship
from orders.services.ordering import create_order
from orders.services.settlement import settle


@override_settings(ENABLE_DEMO_GATEWAY=True, PAYMENT_GATEWAY_SECRET="fixture-only")
class SettlementAcceptanceTests(TransactionTestCase):
    def test_fifty_workers_release_once(self):
        self.assertEqual(connections["default"].vendor, "postgresql")
        users = get_user_model().objects
        buyer = users.create_user("concurrency-buyer")
        seller = users.create_user("concurrency-seller")
        Account.objects.create(user=buyer, available=100, total=100)
        product = Product.objects.create(
            title="Settlement fixture", seller=seller, price=60, condition="like_new"
        )
        order = create_order(buyer=buyer, product_id=product.pk)
        gateway.demo_pay(order.pk, buyer)
        ship(order.pk, seller, "TEST-50")
        self.assertEqual(Account.objects.get(user=buyer).frozen, 60)

        worker_count = 50
        ready = Barrier(worker_count)

        def confirm(index):
            try:
                ready.wait(timeout=20)
                start = perf_counter()
                try:
                    settle(order.pk, buyer)
                except IllegalTransition:
                    outcome = "already_processed"
                else:
                    outcome = "processed"
                return index, outcome, perf_counter() - start
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            results = list(pool.map(confirm, range(1, worker_count + 1)))

        order.refresh_from_db()
        debit = Account.objects.get(user=buyer)
        credit = Account.objects.get(user=seller)
        rows = LedgerEntry.objects.filter(reference=order.pk)
        payments = list(rows.filter(kind=LedgerEntry.Kind.PAYMENT).values_list("owner_id", "total_delta"))
        incomes = list(rows.filter(kind=LedgerEntry.Kind.INCOME).values_list("owner_id", "total_delta"))
        matching_audit = AuditEvent.objects.filter(action="order.confirm", target=f"order:{order.pk}").count()
        outcomes = [outcome for _, outcome, _ in results]
        slowest = max(seconds for _, _, seconds in results)
        for index, outcome, seconds in results:
            print(f"worker={index:02d} outcome={outcome} elapsed_ms={seconds * 1000:.2f}")
        print(
            f"processed={outcomes.count('processed')} already_processed={outcomes.count('already_processed')} "
            f"payments={len(payments)} incomes={len(incomes)} audit={matching_audit} "
            f"buyer_total={debit.total} buyer_frozen={debit.frozen} seller_total={credit.total} "
            f"seller_frozen={credit.frozen} slowest_ms={slowest * 1000:.2f}"
        )

        self.assertEqual(outcomes.count("processed"), 1)
        self.assertEqual(outcomes.count("already_processed"), 49)
        self.assertEqual(order.status, OrderStatus.COMPLETED)
        self.assertEqual((debit.available, debit.frozen, debit.total), (40, 0, 40))
        self.assertEqual((credit.available, credit.frozen, credit.total), (60, 0, 60))
        self.assertEqual(debit.total + credit.total, 100)
        self.assertEqual(payments, [(buyer.pk, -60)])
        self.assertEqual(incomes, [(seller.pk, 60)])
        self.assertEqual(matching_audit, 1)
        self.assertLess(slowest, 10)

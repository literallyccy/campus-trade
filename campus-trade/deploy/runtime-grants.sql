-- Run after migrations, so new tables and sequences are also granted.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, campus_trade_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO campus_trade_app;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, campus_trade_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO campus_trade_app;

REVOKE INSERT, UPDATE, DELETE ON TABLE public.django_migrations FROM campus_trade_app;
REVOKE UPDATE, DELETE ON TABLE
    public.core_auditevent,
    public.accounts_ledgerentry,
    public.orders_ordersnapshot,
    public.orders_evidence,
    public.orders_vote
FROM campus_trade_app;

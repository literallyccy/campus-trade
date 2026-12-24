import django.db.models.deletion
import django.db.models.expressions
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_division_membership_division'),
        ('core', '0002_append_only'),
    ]

    operations = [
        migrations.CreateModel(
            name='LedgerEntry',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('owner_id', models.PositiveBigIntegerField()),
                ('reference', models.UUIDField(null=True)),
                ('event', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='core.auditevent')),
                ('kind', models.CharField(choices=[('opening', '期初余额'), ('topup', '充值到账'), ('freeze', '下单冻结'), ('cancel', '取消解冻'), ('expire', '超时解冻'), ('refund', '仲裁退款'), ('payment', '货款支出'), ('income', '卖出收款'), ('reset', '余额调整')], max_length=12)),
                ('occurred_at', models.DateTimeField()),
                ('available_delta', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('frozen_delta', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('total_delta', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('available_after', models.DecimalField(decimal_places=2, max_digits=12)),
                ('frozen_after', models.DecimalField(decimal_places=2, max_digits=12)),
                ('total_after', models.DecimalField(decimal_places=2, max_digits=12)),
            ],
            options={
                'ordering': ('-id',),
                'default_permissions': ('view',),
                'indexes': [models.Index(fields=['owner_id', '-id'], name='ledger_owner_latest')],
                'constraints': [models.UniqueConstraint(fields=('owner_id', 'event'), name='ledger_owner_event'), models.UniqueConstraint(fields=('owner_id', 'reference', 'kind'), name='ledger_owner_ref_kind'), models.UniqueConstraint(condition=models.Q(('kind', 'opening')), fields=('owner_id',), name='ledger_one_opening'), models.CheckConstraint(condition=models.Q(('available_after__gte', 0), ('frozen_after__gte', 0), ('total_after', django.db.models.expressions.CombinedExpression(models.F('available_after'), '+', models.F('frozen_after'))), ('total_delta', django.db.models.expressions.CombinedExpression(models.F('available_delta'), '+', models.F('frozen_delta')))), name='ledger_balanced'), models.CheckConstraint(condition=models.Q(models.Q(('available_delta', 0), ('event__isnull', True), ('frozen_delta', 0), ('kind', 'opening'), ('reference__isnull', True)), models.Q(('event__isnull', False), models.Q(('kind', 'opening'), _negated=True)), _connector='OR'), name='ledger_event_or_opening')],
            },
        ),
        # 原有账户只记录切换时的余额，不用旧订单倒推历史入账。
        migrations.RunSQL(
            """
            LOCK TABLE accounts_account IN SHARE ROW EXCLUSIVE MODE;
            INSERT INTO accounts_ledgerentry
                (owner_id, kind, occurred_at, available_delta, frozen_delta, total_delta,
                 available_after, frozen_after, total_after)
            SELECT user_id, 'opening', statement_timestamp(), 0, 0, 0, available, frozen, total
            FROM accounts_account WHERE total > 0;

            CREATE FUNCTION campus_ledger_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Ledger entries are append only' USING ERRCODE = '23514';
            END;
            $$;
            CREATE TRIGGER ledger_immutable BEFORE UPDATE OR DELETE ON accounts_ledgerentry
                FOR EACH ROW EXECUTE FUNCTION campus_ledger_immutable();
            """,
            """
            DROP TRIGGER ledger_immutable ON accounts_ledgerentry;
            DROP FUNCTION campus_ledger_immutable();
            """,
        ),
    ]

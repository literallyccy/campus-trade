from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('orders', '0004_order_shipped_at_order_tracking_number_dispute_topup_and_more')]

    operations = [
        # 旧订单没有可信的历史描述和照片，不用当前在售内容回填。
        migrations.CreateModel(
            name='OrderSnapshot',
            fields=[
                ('order', models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT, primary_key=True,
                    related_name='snapshot', serialize=False, to='orders.order')),
                ('title', models.CharField(max_length=100)),
                ('description', models.TextField(blank=True)),
                ('category', models.CharField(max_length=32)),
                ('condition', models.CharField(max_length=32)),
                ('campus', models.CharField(blank=True, max_length=32)),
                ('photo', models.ImageField(blank=True, upload_to='')),
                ('gallery', models.JSONField(default=list)),
            ],
        ),
        migrations.RunSQL(
            """
            CREATE FUNCTION campus_order_snapshot_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Order snapshots are immutable' USING ERRCODE = '23514';
            END;
            $$;
            CREATE TRIGGER snapshot_immutable BEFORE UPDATE OR DELETE ON orders_ordersnapshot
                FOR EACH ROW EXECUTE FUNCTION campus_order_snapshot_immutable();
            CREATE TRIGGER order_terms_immutable BEFORE UPDATE OF amount_snapshot, product_id,
                seller_id, buyer_id ON orders_order FOR EACH ROW
                WHEN ((OLD.amount_snapshot, OLD.product_id, OLD.seller_id, OLD.buyer_id)
                    IS DISTINCT FROM (NEW.amount_snapshot, NEW.product_id, NEW.seller_id, NEW.buyer_id))
                EXECUTE FUNCTION campus_order_snapshot_immutable();
            """,
            """
            DROP TRIGGER order_terms_immutable ON orders_order;
            DROP TRIGGER snapshot_immutable ON orders_ordersnapshot;
            DROP FUNCTION campus_order_snapshot_immutable();
            """,
        ),
    ]

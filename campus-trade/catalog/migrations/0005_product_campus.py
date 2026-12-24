from django.db import migrations, models


def backfill_campus(apps, schema_editor):
    """按卖家所属校区回填存量商品的校区；没有校区的卖家保持未分区。"""
    Membership = apps.get_model("accounts", "Membership")
    Product = apps.get_model("catalog", "Product")
    for membership in Membership.objects.exclude(campus="").values_list("user_id", "campus"):
        Product.objects.filter(seller_id=membership[0], campus="").update(campus=membership[1])


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_leaverequest"),
        ("catalog", "0004_withdrawn_status"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="campus",
            field=models.CharField(blank=True, db_index=True, max_length=32, verbose_name="校区"),
        ),
        migrations.RunPython(backfill_campus, migrations.RunPython.noop),
    ]

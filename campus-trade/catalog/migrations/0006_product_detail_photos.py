from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0005_product_campus")]

    operations = [
        migrations.AddField(
            model_name="product",
            name="detail_photo_1",
            field=models.ImageField(blank=True, upload_to="products/%Y/%m/", verbose_name="细节图 1"),
        ),
        migrations.AddField(
            model_name="product",
            name="detail_photo_2",
            field=models.ImageField(blank=True, upload_to="products/%Y/%m/", verbose_name="细节图 2"),
        ),
    ]

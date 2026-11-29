from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('catalog', '0007_repair_order_discount_columns'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='fulfillment_method',
            field=models.CharField(
                choices=[('courier', 'Dikirim Ekspedisi'), ('self_pickup', 'Ambil Sendiri di Pabrik')],
                default='courier',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='order',
            name='pickup_date',
            field=models.DateField(blank=True, null=True),
        ),
    ]

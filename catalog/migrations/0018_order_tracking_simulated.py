from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0017_cartitem"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="tracking_simulated",
            field=models.BooleanField(default=False),
        ),
    ]

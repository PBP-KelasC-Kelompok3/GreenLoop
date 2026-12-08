from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('scheduling', '0016_alter_pickupschedule_estimated_weight'),
    ]

    operations = [
        migrations.AddField(
            model_name='pickupschedule',
            name='cancellation_reason',
            field=models.CharField(blank=True, default='', max_length=240),
        ),
    ]

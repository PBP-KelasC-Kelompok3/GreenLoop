from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('waste_reward', '0003_rewardtransaction_wr_reward_user_date_idx_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='rewardvoucher',
            name='target',
            field=models.CharField(
                choices=[
                    ('mitra', 'Khusus Mitra'),
                    ('consumer', 'Khusus Konsumen'),
                    ('all', 'Mitra dan Konsumen'),
                ],
                default='mitra',
                max_length=8,
            ),
        ),
    ]

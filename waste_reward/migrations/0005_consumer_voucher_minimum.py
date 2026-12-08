from django.db import migrations, models
from django.db.models import Q


def make_consumer_vouchers_free(apps, schema_editor):
    RewardVoucher = apps.get_model('waste_reward', 'RewardVoucher')
    RewardVoucher.objects.filter(target='consumer').update(points_cost=0)


class Migration(migrations.Migration):
    dependencies = [
        ('waste_reward', '0004_rewardvoucher_target'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='rewardvoucher',
            name='wr_voucher_cost_positive',
        ),
        migrations.RunPython(make_consumer_vouchers_free, migrations.RunPython.noop),
        migrations.AddField(
            model_name='rewardvoucher',
            name='minimum_subtotal',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterField(
            model_name='rewardvoucher',
            name='points_cost',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddConstraint(
            model_name='rewardvoucher',
            constraint=models.CheckConstraint(
                condition=Q(('points_cost', 0), ('target', 'consumer')) | Q(('points_cost__gt', 0), ('target__in', ('mitra', 'all'))),
                name='wr_voucher_cost_matches_audience',
            ),
        ),
    ]

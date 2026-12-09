import re

from django.db import migrations

OLD_PREFIX = 'Setoran terverifikasi · '


def humanize(apps, schema_editor):
    """Ganti referensi internal ("scheduling.pickupschedule:12") di riwayat poin."""
    RewardTransaction = apps.get_model('waste_reward', 'RewardTransaction')
    rows = RewardTransaction.objects.filter(
        kind='pickup', description__startswith=OLD_PREFIX,
    )
    for row in rows.iterator():
        text = 'Setoran limbah terverifikasi'
        if row.weight_kg is not None:
            kg = f'{row.weight_kg:.1f}'
            if kg.endswith('.0'):
                kg = kg[:-2]
            text += f' · {kg.replace(".", ",")} kg'
        match = re.fullmatch(r'scheduling\.pickupschedule:(\d+)', row.source_reference or '')
        if match:
            text += f' · Pikap #{match.group(1)}'
        row.description = text
        row.save(update_fields=['description'])


class Migration(migrations.Migration):
    dependencies = [
        ('waste_reward', '0006_remove_seeded_reward_vouchers'),
    ]

    operations = [
        migrations.RunPython(humanize, migrations.RunPython.noop),
    ]

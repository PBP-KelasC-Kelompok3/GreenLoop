from django.db import migrations


SEEDED_VOUCHER_CODES = (
    "diskon-10000",
    "diskon-25000",
    "gratis-ongkir",
    "diskon-grosir-b2b",
    "SEED-VOUCHER-1",
    "SEED-VOUCHER-2",
    "SEED-VOUCHER-3",
    "SEED-VOUCHER-4",
)


def remove_seeded_vouchers(apps, schema_editor):
    RewardVoucher = apps.get_model("waste_reward", "RewardVoucher")
    database = schema_editor.connection.alias
    vouchers = RewardVoucher.objects.using(database).filter(code__in=SEEDED_VOUCHER_CODES)
    for voucher in vouchers.iterator():
        # Keep vouchers referenced by a user's earned voucher history, but
        # remove them from the redeemable catalog.
        if voucher.redemptions.using(database).exists():
            RewardVoucher.objects.using(database).filter(pk=voucher.pk).update(is_active=False)
        else:
            RewardVoucher.objects.using(database).filter(pk=voucher.pk).delete()


class Migration(migrations.Migration):
    dependencies = [("waste_reward", "0005_consumer_voucher_minimum")]

    operations = [
        migrations.RunPython(remove_seeded_vouchers, migrations.RunPython.noop),
    ]

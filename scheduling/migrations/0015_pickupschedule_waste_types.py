from django.db import migrations, models


def copy_legacy_waste_type(apps, schema_editor):
    PickupSchedule = apps.get_model("scheduling", "PickupSchedule")
    for pickup in PickupSchedule.objects.all().only("pk", "waste_type").iterator():
        pickup.waste_types = [pickup.waste_type] if pickup.waste_type else []
        pickup.save(update_fields=["waste_types"])


class Migration(migrations.Migration):
    dependencies = [("scheduling", "0014_limit_pickup_armada_and_weight")]

    operations = [
        migrations.AddField(
            model_name="pickupschedule",
            name="waste_types",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.RunPython(copy_legacy_waste_type, migrations.RunPython.noop),
    ]

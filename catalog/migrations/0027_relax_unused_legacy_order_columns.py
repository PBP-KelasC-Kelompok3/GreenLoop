from django.db import migrations


def relax_unused_legacy_order_columns(apps, schema_editor):
    """Allow inserts into old Order tables with obsolete required columns.

    Historical PWS databases can retain columns from earlier Order schemas.
    The current application does not write those columns, so NOT NULL on an
    unmapped column prevents every new order from being inserted. Keep their
    existing values, but allow future rows to leave these obsolete columns NULL.
    """
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return

    model = apps.get_model("catalog", "Order")
    table = model._meta.db_table
    managed_columns = {field.column for field in model._meta.local_concrete_fields}
    if table not in connection.introspection.table_names():
        return

    with connection.cursor() as cursor:
        columns = connection.introspection.get_table_description(cursor, table)

    for column in columns:
        if (
            column.name not in managed_columns
            and not column.null_ok
            and column.default is None
        ):
            schema_editor.execute(
                f"ALTER TABLE {schema_editor.quote_name(table)} "
                f"ALTER COLUMN {schema_editor.quote_name(column.name)} DROP NOT NULL"
            )


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0026_order_legacy_address_compat"),
    ]

    operations = [
        migrations.RunPython(
            relax_unused_legacy_order_columns,
            reverse_code=migrations.RunPython.noop,
        ),
    ]

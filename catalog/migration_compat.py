from django.apps import apps as runtime_apps
from django.db.migrations.operations.base import Operation


class AddMissingFields(Operation):
    """Add fields only when the merged database does not already have them."""

    reduces_to_sql = False
    reversible = True

    def __init__(self, model_keys):
        self.model_keys = model_keys

    def deconstruct(self):
        return (self.__class__.__name__, [self.model_keys], {})

    def state_forwards(self, app_label, state):
        pass

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        connection = schema_editor.connection
        table_names = set(connection.introspection.table_names())
        for model_app, model_name in self.model_keys:
            try:
                model = to_state.apps.get_model(model_app, model_name)
            except LookupError:
                # Some merged migrations create a table before its CreateModel
                # operation is added to migration state. Use the installed model
                # for that table; later state operations still establish history.
                model = runtime_apps.get_model(model_app, model_name)
            table = model._meta.db_table
            try:
                old_model = from_state.apps.get_model(model_app, model_name)
            except LookupError:
                old_model = None
            if table not in table_names:
                schema_editor.create_model(model)
                table_names.add(table)
                continue
            old_names = {field.name for field in old_model._meta.local_fields} if old_model else set()
            columns = {
                column.name
                for column in connection.introspection.get_table_description(
                    schema_editor.connection.cursor(), table
                )
            }
            for field in model._meta.local_fields:
                if field.name not in old_names and field.column not in columns:
                    schema_editor.add_field(model, field)
                    columns.add(field.column)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        # Keep columns that may have been created by the other side of the merge.
        pass

    def describe(self):
        return "Add missing catalog fields while merging migration histories"


class EnsureFields(Operation):
    """Repair database columns that may be absent despite recorded migrations."""

    reduces_to_sql = False
    reversible = True

    def __init__(self, model_key, field_names):
        self.model_key = model_key
        self.field_names = field_names

    def deconstruct(self):
        return (self.__class__.__name__, [self.model_key, self.field_names], {})

    def state_forwards(self, app_label, state):
        pass

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model_app, model_name = self.model_key
        model = to_state.apps.get_model(model_app, model_name)
        connection = schema_editor.connection
        table = model._meta.db_table
        table_names = set(connection.introspection.table_names())
        if table not in table_names:
            schema_editor.create_model(model)
            return

        for field_name in self.field_names:
            field = model._meta.get_field(field_name)
            with connection.cursor() as cursor:
                columns = {
                    column.name
                    for column in connection.introspection.get_table_description(cursor, table)
                }
            if field.column not in columns:
                schema_editor.add_field(model, field)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        # This migration only repairs existing schema; do not remove data on rollback.
        pass

    def describe(self):
        return f"Ensure {', '.join(self.field_names)} columns exist on {self.model_key[1]}"


class AddFieldIfMissing(Operation):
    """Add a model field while preserving a matching column in legacy schemas."""

    reduces_to_sql = False
    reversible = True

    def __init__(self, model_name, name, field):
        self.model_name = model_name
        self.name = name
        self.field = field

    def deconstruct(self):
        return (self.__class__.__name__, [self.model_name, self.name, self.field], {})

    def state_forwards(self, app_label, state):
        state.add_field(
            app_label, self.model_name, self.name, self.field,
            preserve_default=True,
        )

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.model_name)
        connection = schema_editor.connection
        table = model._meta.db_table
        if table not in connection.introspection.table_names():
            schema_editor.create_model(model)
            return

        with connection.cursor() as cursor:
            columns = {
                column.name
                for column in connection.introspection.get_table_description(cursor, table)
            }
        field = model._meta.get_field(self.name)
        if field.column not in columns:
            schema_editor.add_field(model, field)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        # Keep the field/column on rollback to avoid removing legacy data.
        pass

    def describe(self):
        return f"Add {self.name} to {self.model_name} if its database column is missing"

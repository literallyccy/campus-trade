from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('core', '0001_initial')]
    operations = [
        migrations.RunSQL(
            """
            CREATE FUNCTION campus_audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Audit events are append only' USING ERRCODE = '23514';
            END;
            $$;
            CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE ON core_auditevent
                FOR EACH ROW EXECUTE FUNCTION campus_audit_immutable();
            """,
            """
            DROP TRIGGER audit_immutable ON core_auditevent;
            DROP FUNCTION campus_audit_immutable();
            """,
        ),
    ]

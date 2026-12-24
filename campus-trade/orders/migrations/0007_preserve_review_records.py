from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('orders', '0006_dispute_evidence')]

    operations = [
        migrations.RunSQL(
            """
            CREATE FUNCTION campus_preserve_review_records() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Submitted review records cannot be changed' USING ERRCODE = '23514';
            END;
            $$;
            CREATE TRIGGER evidence_append_only BEFORE UPDATE OR DELETE ON orders_evidence
                FOR EACH ROW EXECUTE FUNCTION campus_preserve_review_records();
            CREATE TRIGGER vote_append_only BEFORE UPDATE OR DELETE ON orders_vote
                FOR EACH ROW EXECUTE FUNCTION campus_preserve_review_records();

            -- NOT VALID 仅跳过对历史行的回扫。空理由旧票保留，新票必须有理由。
            ALTER TABLE orders_vote ADD CONSTRAINT new_vote_has_reason
                CHECK (reason ~ '[^[:space:]]') NOT VALID;
            ALTER TABLE orders_evidence ADD CONSTRAINT evidence_has_body
                CHECK (body ~ '[^[:space:]]');
            """,
            """
            ALTER TABLE orders_evidence DROP CONSTRAINT evidence_has_body;
            ALTER TABLE orders_vote DROP CONSTRAINT new_vote_has_reason;
            DROP TRIGGER vote_append_only ON orders_vote;
            DROP TRIGGER evidence_append_only ON orders_evidence;
            DROP FUNCTION campus_preserve_review_records();
            """,
        )
    ]

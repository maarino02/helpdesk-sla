"""No temporary tables or functions for roles other than the owner.

PostgreSQL grants TEMPORARY on every new database to PUBLIC, that is, to every
role. The application never needs it, and pg_temp is the one schema where
helpdesk_app could still create a function: the first step of the classic
attack on row-level security, a function that reports the rows it is called
with (tests/test_isolation.py). The policies already stop that attack; this
closes the door before it.

Here and not in docker/postgres/roles.sql: the test database is created by
pytest as helpdesk_owner and roles.sql never runs on it, while migrations run
on every database. The owner of the database may revoke it, and keeps the
privilege itself. current_database() because the name differs between
development, tests and production.
"""

from django.db import migrations

REVOKE = """
DO $$
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
END
$$;
"""

GRANT = """
DO $$
BEGIN
    EXECUTE format('GRANT TEMPORARY ON DATABASE %I TO PUBLIC', current_database());
END
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0003_rls_login_and_column_guard"),
    ]

    operations = [
        migrations.RunSQL(sql=REVOKE, reverse_sql=GRANT),
    ]

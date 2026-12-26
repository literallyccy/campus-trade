"""Apply production migrations and grant runtime access using the schema owner."""
import os
from pathlib import Path

import django
from django.core.management import call_command
from django.db import connection, transaction


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    call_command("migrate", interactive=False)
    grants = Path(__file__).with_name("runtime-grants.sql").read_text(encoding="utf-8")
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(grants)


if __name__ == "__main__":
    main()

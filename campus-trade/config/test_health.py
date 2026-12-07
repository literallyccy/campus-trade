from unittest.mock import patch

from django.db import OperationalError
from django.test import SimpleTestCase


class HealthTests(SimpleTestCase):
    def test_database_unavailable(self):
        with patch("config.urls.connection",
                   ) as db:
            db.cursor.side_effect = OperationalError("private diagnostic detail")
            with self.assertLogs("config.urls", level="ERROR"):
                response = self.client.get("/health/")

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"PostgreSQL: FAILED", response.content)
        self.assertNotIn(b"private diagnostic detail", response.content)

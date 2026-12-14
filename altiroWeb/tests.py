from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from altiroWeb.settings import _database_config_from_url


class DatabaseConfigFromUrlTests(SimpleTestCase):
    def test_decodes_credentials_and_reads_neon_connection_options(self):
        config = _database_config_from_url(
            "postgresql://db%2Buser:p%40ss%3Aword@db.example:6432/app"
            "?sslmode=require&channel_binding=require&connect_timeout=8"
        )

        self.assertEqual(config["USER"], "db+user")
        self.assertEqual(config["PASSWORD"], "p@ss:word")
        self.assertEqual(config["NAME"], "app")
        self.assertEqual(config["HOST"], "db.example")
        self.assertEqual(config["PORT"], 6432)
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")
        self.assertEqual(config["OPTIONS"]["channel_binding"], "require")
        self.assertEqual(config["OPTIONS"]["connect_timeout"], "8")
        self.assertEqual(config["CONN_MAX_AGE"], 0)

    def test_rejects_non_postgresql_urls(self):
        with self.assertRaises(ImproperlyConfigured):
            _database_config_from_url("sqlite:///db.sqlite3")

    def test_requires_a_database_name(self):
        with self.assertRaises(ImproperlyConfigured):
            _database_config_from_url("postgresql://user:pass@db.example")

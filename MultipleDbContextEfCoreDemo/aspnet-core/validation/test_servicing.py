"""离线核对 R5 的 Provider 要求和空库迁移版本。"""
from pathlib import Path
import runpy
import unittest

from verify_packages import PROVIDER

verify_database = runpy.run_path(str(Path(__file__).with_name("verify-r5.py")))["verify_database"]


class ServicingTests(unittest.TestCase):
    def test_provider_versions(self):
        self.assertEqual(PROVIDER, {
            "Microsoft.EntityFrameworkCore": "10.0.16",
            "Microsoft.EntityFrameworkCore.Abstractions": "10.0.16",
            "Microsoft.EntityFrameworkCore.Relational": "10.0.16",
            "Microsoft.EntityFrameworkCore.SqlServer": "10.0.16",
            "Microsoft.Data.SqlClient": "6.1.8",
        })

    def test_fresh_second_database_rejects_old_provider(self):
        rows = ["MIGRATION|Init|10.0.16", "TABLE|dbo.Courses", "TABLE|dbo.__EFMigrationsHistory",
                "PERSONS_ABSENT|208|Persons", "COURSES_COUNT|0"]
        verify_database(rows, ["Init"], "Second", None)
        rows[0] = "MIGRATION|Init|10.0.15"
        with self.assertRaisesRegex(RuntimeError, "迁移 ID 或版本"):
            verify_database(rows, ["Init"], "Second", None)

"""固定来源版本，升级只允许追加本次迁移。"""
from copy import deepcopy
import unittest

from lab import upgraded


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.before = {
            "database": [{"name": "sample"}],
            "migrations": [{"MigrationId": str(i), "ProductVersion": "8.0.1"} for i in range(28)],
            "column": [{"type": "nvarchar", "max_length": 2048}],
        }
        self.after = deepcopy(self.before)
        self.after["column"][0]["max_length"] = -1
        self.after["migrations"].append({
            "MigrationId": "20261203100303_R5SqlServerModelAlignment", "ProductVersion": "10.0.16",
        })

    def test_current_and_archive_do_not_substitute_for_each_other(self):
        upgraded(self.before, self.after)
        with self.assertRaisesRegex(ValueError, "升级迁移历史"):
            upgraded(self.before, self.after, ef_version="10.0.15")
        self.after["migrations"][-1]["ProductVersion"] = "10.0.15"
        upgraded(self.before, self.after, ef_version="10.0.15")
        with self.assertRaisesRegex(ValueError, "升级迁移历史"):
            upgraded(self.before, self.after)

    def test_old_row_cannot_be_rewritten(self):
        self.after["migrations"][0]["ProductVersion"] = "10.0.16"
        with self.assertRaisesRegex(ValueError, "升级迁移历史"):
            upgraded(self.before, self.after)

    def test_wrong_migration_id_is_rejected(self):
        self.after["migrations"][-1]["MigrationId"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "升级迁移历史"):
            upgraded(self.before, self.after)

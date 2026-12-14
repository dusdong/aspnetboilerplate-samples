"""固定来源版本，升级只允许追加本次迁移。"""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from audit_replay import replay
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

    def test_audit_replay_rejects_current_receipts_by_default(self):
        with patch("audit_replay.read", side_effect=[self.before, self.after, self.after]):
            with self.assertRaisesRegex(ValueError, "升级迁移历史"):
                replay(Path("."), [])

    def test_current_audit_rejects_archived_receipts(self):
        self.after["migrations"][-1]["ProductVersion"] = "10.0.15"
        with patch("audit_replay.read", side_effect=[self.before, self.after, self.after]):
            with self.assertRaisesRegex(ValueError, "升级迁移历史"):
                replay(Path("."), [], ef_version="10.0.16")

    def test_old_row_cannot_be_rewritten(self):
        self.after["migrations"][0]["ProductVersion"] = "10.0.16"
        with self.assertRaisesRegex(ValueError, "升级迁移历史"):
            upgraded(self.before, self.after)

    def test_wrong_migration_id_is_rejected(self):
        self.after["migrations"][-1]["MigrationId"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "升级迁移历史"):
            upgraded(self.before, self.after)

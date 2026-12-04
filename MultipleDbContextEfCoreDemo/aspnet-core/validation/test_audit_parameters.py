"""离线复验 Default 历史审计列的参数核验器。"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from verify_audit_parameters import verify


class AuditParameterTests(unittest.TestCase):
    def setUp(self):
        self.database = "AuditOffline_Default"
        self.marker = "offline-audit"
        self.session = {
            "database": self.database, "store": "Abp.Auditing.AuditingStore",
            "service": "AuditParameterService", "method": "EchoAsync", "tenantId": 1, "userId": 2,
        }
        events = [{"observation": "audit-session", "data": self.session}]
        self.before = f"COLUMN|{self.database}|nvarchar|2048\nADMIN|1|2"
        self.rows = []
        self.calls = []
        for row_id, size in ((41, 1024), (42, 1025)):
            tag = f"{self.marker}-{size}"
            value = tag.ljust(size - len('{"value":""}'), "x")
            original = json.dumps({"value": value}, separators=(",", ":"))
            stored = original if size == 1024 else original[:1021] + "..."
            events.extend([
                {"observation": "audit-input", "data": {"tag": tag, "length": size, "serialized": original}},
                {"observation": "audit-result", "data": {"tag": tag, "result": value}},
            ])
            self.rows.append(f"ROW|{row_id}|1|2|AuditParameterService|EchoAsync|2048|{stored}")
            self.calls.append({
                "tag": tag, "id": row_id, "serialized": original, "result": value, "parameters": stored,
                "storedBytes": 2048, "beforeRows": 0, "afterRows": 1,
            })
        self.probe = "\n".join(json.dumps(event) for event in events)

    def verify_rows(self):
        return verify(self.database, self.marker, self.probe, self.before, "\n".join([self.before, *self.rows]))

    def assert_rejected(self, reason):
        with self.assertRaises(ValueError) as error:
            self.verify_rows()
        self.assertEqual(str(error.exception), reason)

    def test_complete_receipt(self):
        self.assertEqual(self.verify_rows(), {
            "session": self.session, "column": "nvarchar(1024)", "calls": self.calls,
        })

    def test_missing_sql_row(self):
        self.rows.pop()
        self.assert_rejected("offline-audit-1025 应读回一条审计记录，实得 0 条。")

    def test_wrong_truncation_with_same_length(self):
        original = self.rows[1]
        changed = original.replace("xxx", "yxx", 1)
        self.assertNotEqual(changed, original)
        self.assertEqual(len(changed), len(original))
        self.rows[1] = changed
        self.assert_rejected("offline-audit-1025 存储参数全文不符。")

    def test_wrong_user_with_correct_parameters(self):
        self.rows[1] = self.rows[1].replace("ROW|42|1|2|", "ROW|42|1|3|", 1)
        self.assert_rejected("offline-audit-1025 用户、租户、服务或方法不符。")


class ChineseAuditParameterTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Path(__file__).resolve().parent / "audit-zh"
        self.expected = json.loads((self.fixture / "audit-check.log").read_bytes())
        self.database = self.expected["session"]["database"]
        self.tag = self.expected["calls"][1]["tag"]
        self.marker = self.tag.removesuffix("-1025")

    def replay(self, after):
        script = self.fixture.parent / "verify_audit_parameters.py"
        return subprocess.run(
            [sys.executable, "-E", "-S", "-B", str(script), "--chinese", self.database, self.marker,
             str(self.fixture / "probe.log"), str(self.fixture / "audit-before.log"), str(after)],
            text=True, capture_output=True,
        )

    def test_chinese_sql_receipt(self):
        result = self.replay(self.fixture / "audit-after.log")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.expected)

    def test_chinese_wrong_prefix_same_length(self):
        original = (self.fixture / "audit-after.log").read_text()
        lines = original.splitlines(keepends=True)
        index, = [i for i, line in enumerate(lines) if self.tag in line]
        row = lines[index]
        self.assertEqual(row.count("中"), 1)
        changed = row.replace("中", "文", 1)
        self.assertIn(self.tag, changed)
        self.assertIn("|2048|", changed)
        self.assertTrue(changed.rstrip().endswith("..."))
        self.assertEqual(len(row.encode("utf-16-le")), len(changed.encode("utf-16-le")))
        lines[index] = changed
        with tempfile.TemporaryDirectory() as temp:
            after = Path(temp) / "audit-after.log"
            after.write_text("".join(lines))
            result = self.replay(after)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(result.stderr.splitlines()[-1], f"ValueError: {self.tag} 存储参数全文不符。")


if __name__ == "__main__":
    unittest.main()

"""用合成探针日志和独立 SQL 快照复验同一个回滚审计核验器。"""

import json
import unittest

from verify_audit_rollback import verify


def event(name, data):
    return json.dumps({"observation": name, "data": data})


class AuditRollbackTests(unittest.TestCase):
    def setUp(self):
        self.database = "AuditOffline_Default"
        self.marker = "offline"
        self.before = f"DATABASE|{self.database}\nADMIN|1|2"
        self.after_commit = self.before + "\nPERSON|31|offline-commit"
        self.logs = {}
        self.expected = {}
        for scenario, person_id, audit_id in (("commit", 31, 41), ("rollback", 32, 42)):
            tag = f"{self.marker}-{scenario}"
            failed = scenario == "rollback"
            session = dict(database=self.database, tenantId=1, userId=2, marker=tag,
                           store="Abp.Auditing.AuditingStore", service="AuditedPersonService", method="WriteAsync")
            inside = dict(database=self.database, id=person_id, marker=tag, count=1,
                          unit="Abp.EntityFrameworkCore.Uow.EfCoreUnitOfWork",
                          transaction="Microsoft.Data.SqlClient.SqlTransaction")
            caller = (dict(marker=tag, type="ExpectedAuditRollback", message=tag) if failed
                      else dict(marker=tag, id=person_id))
            self.logs[scenario] = "\n".join([
                event("rollback-session", session), event("person-in-transaction", inside),
                event("caller-exception" if failed else "caller-return", caller),
            ])
            parameters = json.dumps({"marker": tag, "fail": failed}, separators=(",", ":"))
            audit = [str(audit_id), "1", "2", "AuditedPersonService", "WriteAsync", parameters,
                     tag if failed else "<NULL>", f"ExpectedAuditRollback: {tag}" if failed else "<NULL>"]
            sql_row = "\nAUDIT|" + "|".join(audit)
            if failed:
                self.final = self.after_commit + sql_row
            else:
                self.after_commit += sql_row
            self.expected[scenario] = dict(session=session, inTransaction=inside, caller=caller,
                                           personRows=[] if failed else [[str(person_id), tag]], auditRow=audit)

    def verify_receipt(self):
        return verify(self.database, self.marker, self.before, self.after_commit, self.final,
                      self.logs["commit"], self.logs["rollback"])

    def assert_rejected(self, reason):
        with self.assertRaises(ValueError) as error:
            self.verify_receipt()
        self.assertEqual(str(error.exception), reason)

    def test_complete_receipt(self):
        for scenario, log in self.logs.items():
            session, inside, caller = log.splitlines()
            self.logs[scenario] = "\n".join([session, inside, "普通运行输出", event("runtime", {"stage": "probe"}), caller])
        self.assertEqual(self.verify_receipt(), self.expected)

    def assert_reversed_read(self, scenario, terminal):
        session, inside, caller = self.logs[scenario].splitlines()
        self.logs[scenario] = "\n".join([session, caller, inside])
        self.assert_rejected(f"offline-{scenario} 的 person-in-transaction 晚于 {terminal}。")

    def test_commit_read_after_return(self):
        self.assert_reversed_read("commit", "caller-return")

    def test_rollback_read_after_exception(self):
        self.assert_reversed_read("rollback", "caller-exception")

    def test_missing_failure_audit(self):
        self.final = self.after_commit
        self.assert_rejected("offline-rollback 应有一条审计记录，实得 0 条。")

    def test_commit_with_exception(self):
        self.logs["commit"] += "\n" + event("caller-exception", {
            "marker": "offline-commit", "type": "ExpectedAuditRollback", "message": "offline-commit",
        })
        self.assert_rejected("offline-commit 需要唯一调用方终态，实得 ['caller-return', 'caller-exception']。")

    def test_rollback_with_return(self):
        self.logs["rollback"] += "\n" + event("caller-return", {"marker": "offline-rollback", "id": 32})
        self.assert_rejected("offline-rollback 需要唯一调用方终态，实得 ['caller-exception', 'caller-return']。")


if __name__ == "__main__":
    unittest.main()

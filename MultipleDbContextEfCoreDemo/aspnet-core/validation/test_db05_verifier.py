"""离线复验 DB-05 核验器对构造回执的判定。"""

import json
from pathlib import Path
import runpy
import unittest


verify_scenarios = runpy.run_path(str(Path(__file__).with_name("verify-r5.py")))["verify_scenarios"]


def observation(stage, **data):
    return {"observation": stage, "data": data}


class Db05VerifierTests(unittest.TestCase):
    def setUp(self):
        self.databases = {"Default": "DB05_Offline_Default", "Second": "DB05_Offline_Second"}
        self.snapshots = {
            "Default": ["DATABASE|DB05_Offline_Default", "TABLE|dbo.Persons", "PERSON|11|db05-offline-person"],
            "Second": ["DATABASE|DB05_Offline_Second", "TABLE|dbo.Courses", "COURSE|21|db05-offline-course"],
        }
        self.course_rollback_observed = observation(
            "rollback-observed", entity="Course", database="DB05_Offline_Second", table="dbo.Courses",
            id=22, marker="db05-offline-course-rollback", transaction=True, count=1,
        )
        self.events = [
            observation("write", entity="Person", id=11, completed=True),
            observation("read", entity="Person", id=11, marker="db05-offline-person", count=1),
            observation(
                "rollback-observed", entity="Person", database="DB05_Offline_Default", table="dbo.Persons",
                id=12, marker="db05-offline-person-rollback", transaction=True, count=1,
            ),
            observation(
                "rollback-exception", entity="Person", id=12, marker="db05-offline-person-rollback",
                exception="ExpectedRollbackException",
            ),
            observation("write", entity="Course", id=21, completed=True),
            observation("read", entity="Course", id=21, marker="db05-offline-course", count=1),
            self.course_rollback_observed,
            observation(
                "rollback-exception", entity="Course", id=22, marker="db05-offline-course-rollback",
                exception="ExpectedRollbackException",
            ),
        ]

    def verify_receipt(self):
        probe_output = "\n".join(json.dumps(event) for event in self.events)
        return verify_scenarios(probe_output, self.snapshots, self.databases, "db05-offline")

    def assert_rejected(self, reason):
        with self.assertRaises(RuntimeError) as error:
            self.verify_receipt()
        self.assertEqual(str(error.exception), reason)

    def test_valid_receipt_returns_four_commit_and_rollback_scenarios(self):
        business, scenarios = self.verify_receipt()

        self.assertEqual(business, {"Default": (11, "db05-offline-person"), "Second": (21, "db05-offline-course")})
        self.assertEqual(scenarios, [
            {
                "kind": "Default", "entity": "Person", "database": "DB05_Offline_Default", "table": "dbo.Persons",
                "scenario": "commit", "id": 11, "marker": "db05-offline-person", "independentCount": 1,
            },
            {
                "kind": "Default", "entity": "Person", "database": "DB05_Offline_Default", "table": "dbo.Persons",
                "scenario": "rollback", "id": 12, "marker": "db05-offline-person-rollback", "transactionCount": 1,
                "exception": "ExpectedRollbackException", "independentCount": 0, "committedId": 11, "committedCount": 1,
            },
            {
                "kind": "Second", "entity": "Course", "database": "DB05_Offline_Second", "table": "dbo.Courses",
                "scenario": "commit", "id": 21, "marker": "db05-offline-course", "independentCount": 1,
            },
            {
                "kind": "Second", "entity": "Course", "database": "DB05_Offline_Second", "table": "dbo.Courses",
                "scenario": "rollback", "id": 22, "marker": "db05-offline-course-rollback", "transactionCount": 1,
                "exception": "ExpectedRollbackException", "independentCount": 0, "committedId": 21, "committedCount": 1,
            },
        ])

    def test_missing_course_rollback_observation_is_rejected(self):
        self.events.remove(self.course_rollback_observed)

        self.assert_rejected("Second/Course 的 rollback-observed 观察应恰有一条，实际 0 条。")

    def test_duplicate_course_rollback_observation_is_rejected(self):
        position = self.events.index(self.course_rollback_observed)
        self.events.insert(position, self.course_rollback_observed)

        self.assert_rejected("Second/Course 的 rollback-observed 观察应恰有一条，实际 2 条。")

    def test_course_rollback_observation_in_wrong_database_is_rejected(self):
        self.course_rollback_observed["data"]["database"] = self.databases["Default"]

        self.assert_rejected(
            "Second/Course 的 rollback-observed 应查询 DB05_Offline_Second/dbo.Courses，"
            "实际 ('DB05_Offline_Default', 'dbo.Courses')。"
        )


if __name__ == "__main__":
    unittest.main()

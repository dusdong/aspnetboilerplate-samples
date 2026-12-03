"""离线复验 DB-07 汇总器对完整回执及两种缺证的判定。"""

from copy import deepcopy
import json
from pathlib import Path
import re
import runpy
import unittest


verify_tenant_roles = runpy.run_path(str(Path(__file__).with_name("verify-r5.py")))["verify_tenant_roles"]


def field_values(row, *fields):
    return tuple(row[field] for field in fields)


class Db07VerifierTests(unittest.TestCase):
    def setUp(self):
        self.database = "DB07_Regression_Default"
        self.marker = "db07-test-r4p"
        tenant_name = "db07-592d540c38624bdf9d85feb62480115a"
        administrators = {"host": (None, 101), "a": (17, 103), "b": (29, 109)}
        role_ids = {"host": 1401, "a": 1404, "b": 1409}
        roles = {}
        for side, role_id in role_ids.items():
            name = f"{self.marker}-{side}"
            roles[side] = {"Id": role_id, "Name": name, "DisplayName": name}
        self.tenant_b_role = roles["b"]
        self.snapshots = {
            "Default": [
                "DATABASE|DB07_Regression_Default",
                "TABLE|dbo.AbpRoles",
                "TABLE|dbo.AbpTenants",
                "TENANT|17|Default|Default|1|1|0|shared",
                f"TENANT|29|{tenant_name}|{tenant_name}|1|1|0|shared",
                "ROLE|1401|HOST|db07-test-r4p-host|0|0|0",
                "ROLE|1404|17|db07-test-r4p-a|0|0|0",
                "ROLE|1409|29|db07-test-r4p-b|0|0|0",
                "PERSONS_COUNT|0",
            ],
            "Second": ["DATABASE|DB07_Regression_Second", "TABLE|dbo.Courses", "COURSES_COUNT|0"],
        }
        self.events = []

        def emit(observation, **data):
            self.events.append({"observation": observation, "data": data})

        def session(side, operation):
            tenant_id, user_id = administrators[side]
            emit(
                "db07-session", Side=side, TenantId=tenant_id, UserId=user_id, operation=operation,
                database=self.database, unitTenantId=tenant_id, mayHaveTenant=True, permission="Pages.Roles",
                granted=True, service="Castle.Proxies.RoleAppServiceProxy",
            )

        def visible(side, operation):
            session(side, operation)
            emit("db07-visible", Side=side, operation=operation, visible=[roles[side]])

        def sql(phase):
            rows = [{"TenantId": administrators[side][0], **role} for side, role in roles.items()]
            emit("db07-sql", phase=phase, database=self.database, rows=rows)

        emit("db07-tenant-created", tenantId=29, TenancyName=tenant_name)
        for side, role in roles.items():
            session(side, "create")
            emit("db07-created", Side=side, TenantId=administrators[side][0], **role)
        sql("created")
        for side in roles:
            visible(side, "list")
        for side in ("a", "b"):
            session(side, "update-own")
            roles[side] = {**roles[side], "DisplayName": f"{roles[side]['Name']}-updated"}
            emit("db07-own-updated", Side=side, **roles[side])
            visible(side, "read-own")
        sql("own-updated")
        for side, target in (("a", "b"), ("b", "a")):
            session(side, "update-other")
            target_role = roles[target]
            emit(
                "db07-target-invisible", Side=side, TenantId=administrators[side][0],
                Id=target_role["Id"], Name=target_role["Name"],
                error=(
                    f"Abp.AbpException: There is no role with id: {target_role['Id']}\n"
                    "   at Abp.Authorization.Roles.AbpRoleManager`2.GetRoleByIdAsync(Int32 roleId)\n"
                    "   at MultipleDbContextEfCoreDemo.Roles.RoleAppService.UpdateAsync(RoleDto input)"
                ),
            )
            sql(f"after-{side}-to-{target}")
        emit("db07-complete", database=self.database, marker=self.marker, scenarios=4)

    def verify_receipt(self, events):
        output = "\n".join(json.dumps(event) for event in events)
        return verify_tenant_roles(output, self.snapshots, self.database, self.marker)

    def test_complete_receipt_preserves_role_isolation_results(self):
        report = self.verify_receipt(self.events)

        self.assertEqual(report["database"], "DB07_Regression_Default")
        self.assertEqual(report["marker"], "db07-test-r4p")
        self.assertEqual(report["tenantB"], {
            "tenantId": 29, "TenancyName": "db07-592d540c38624bdf9d85feb62480115a",
        })
        self.assertEqual(
            [field_values(row, "Side", "TenantId", "UserId", "operation") for row in report["sessions"]],
            [
                ("host", None, 101, "create"), ("a", 17, 103, "create"), ("b", 29, 109, "create"),
                ("host", None, 101, "list"), ("a", 17, 103, "list"), ("b", 29, 109, "list"),
                ("a", 17, 103, "update-own"), ("a", 17, 103, "read-own"),
                ("b", 29, 109, "update-own"), ("b", 29, 109, "read-own"),
                ("a", 17, 103, "update-other"), ("b", 29, 109, "update-other"),
            ],
        )
        for session in report["sessions"]:
            self.assertEqual(session["database"], "DB07_Regression_Default")
            self.assertEqual(session["unitTenantId"], session["TenantId"])
            self.assertIs(session["mayHaveTenant"], True)
            self.assertEqual(session["permission"], "Pages.Roles")
            self.assertIs(session["granted"], True)
            self.assertEqual(session["service"], "Castle.Proxies.RoleAppServiceProxy")
        initial_rows = [
            (1401, None, "db07-test-r4p-host", "db07-test-r4p-host"),
            (1404, 17, "db07-test-r4p-a", "db07-test-r4p-a"),
            (1409, 29, "db07-test-r4p-b", "db07-test-r4p-b"),
        ]
        updated_rows = [
            (1401, None, "db07-test-r4p-host", "db07-test-r4p-host"),
            (1404, 17, "db07-test-r4p-a", "db07-test-r4p-a-updated"),
            (1409, 29, "db07-test-r4p-b", "db07-test-r4p-b-updated"),
        ]
        fields = ("Id", "TenantId", "Name", "DisplayName")
        self.assertEqual(
            [field_values(row, "Side", *fields) for row in report["created"]],
            [("host", *initial_rows[0]), ("a", *initial_rows[1]), ("b", *initial_rows[2])],
        )
        self.assertEqual(
            [field_values(row, "Side", "Id", "Name", "DisplayName") for row in report["ownUpdates"]],
            [
                ("a", 1404, "db07-test-r4p-a", "db07-test-r4p-a-updated"),
                ("b", 1409, "db07-test-r4p-b", "db07-test-r4p-b-updated"),
            ],
        )
        self.assertEqual(
            [
                (row["Side"], row["operation"],
                 [field_values(role, "Id", "Name", "DisplayName") for role in row["visible"]])
                for row in report["visible"]
            ],
            [
                ("host", "list", [(1401, "db07-test-r4p-host", "db07-test-r4p-host")]),
                ("a", "list", [(1404, "db07-test-r4p-a", "db07-test-r4p-a")]),
                ("b", "list", [(1409, "db07-test-r4p-b", "db07-test-r4p-b")]),
                ("a", "read-own", [(1404, "db07-test-r4p-a", "db07-test-r4p-a-updated")]),
                ("b", "read-own", [(1409, "db07-test-r4p-b", "db07-test-r4p-b-updated")]),
            ],
        )
        self.assertEqual(
            [
                (*field_values(row, "Side", "TenantId", "Id", "Name"), row["error"].splitlines()[0])
                for row in report["invisibleTargets"]
            ],
            [
                ("a", 17, 1409, "db07-test-r4p-b", "Abp.AbpException: There is no role with id: 1409"),
                ("b", 29, 1404, "db07-test-r4p-a", "Abp.AbpException: There is no role with id: 1404"),
            ],
        )
        self.assertEqual(
            [
                (phase["phase"], phase["database"], [field_values(row, *fields) for row in phase["rows"]])
                for phase in report["roleSql"]
            ],
            [
                ("created", "DB07_Regression_Default", initial_rows),
                ("own-updated", "DB07_Regression_Default", updated_rows),
                ("after-a-to-b", "DB07_Regression_Default", updated_rows),
                ("after-b-to-a", "DB07_Regression_Default", updated_rows),
            ],
        )

    def test_missing_tenant_b_list_is_rejected(self):
        events = deepcopy(self.events)
        tenant_b_list = next(
            event for event in events
            if event["observation"] == "db07-visible"
            and event["data"]["Side"] == "b" and event["data"]["operation"] == "list"
        )
        events.remove(tenant_b_list)

        with self.assertRaises(RuntimeError) as error:
            self.verify_receipt(events)
        reason = str(error.exception)
        self.assertRegex(reason, r"(?i)(?<![a-z0-9-])b(?![a-z0-9-])")
        self.assertRegex(reason, r"(?<![a-z0-9-])list(?![a-z0-9-])")

    def test_missing_tenant_b_role_in_final_sql_is_rejected(self):
        events = deepcopy(self.events)
        rows = next(
            event["data"]["rows"] for event in events
            if event["observation"] == "db07-sql" and event["data"]["phase"] == "after-b-to-a"
        )
        rows.remove(next(row for row in rows if row["Id"] == self.tenant_b_role["Id"]))

        with self.assertRaises(RuntimeError) as error:
            self.verify_receipt(events)
        reason = str(error.exception)
        self.assertIn("after-b-to-a", reason)
        role_name = re.escape(self.tenant_b_role["Name"])
        role_id = self.tenant_b_role["Id"]
        self.assertRegex(reason, rf"(?<![0-9]){role_id}(?![0-9])|(?<![a-z0-9-]){role_name}(?![a-z0-9-])")


if __name__ == "__main__":
    unittest.main()

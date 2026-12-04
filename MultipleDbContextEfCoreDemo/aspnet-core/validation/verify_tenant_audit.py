"""根据租户创建、调用日志和独立 SQL 原件核对四笔受审写入。"""

import argparse
import json
from pathlib import Path

from verify_audit_rollback import require, sql_rows, verify_call


SCENARIOS = (("a", "commit"), ("b", "commit"), ("a", "rollback"), ("b", "rollback"))


def read_administrators(log):
    events = [json.loads(line) for line in log.splitlines() if line.startswith('{"observation":')]

    def one(name):
        rows = [event["data"] for event in events if event["observation"] == name]
        require(len(rows) == 1, f"应有一条 {name} 记录。")
        return rows[0]

    created = one("tenant-audit-tenant-created")
    rows = one("tenant-audit-administrators")
    require(len(rows) == 2 and {row["Side"] for row in rows} == {"a", "b"}, "需要 A、B 两位租户管理员。")
    require(all(isinstance(row[key], int) and row[key] > 0 for row in rows for key in ("TenantId", "UserId"))
            and all(len({row[key] for row in rows}) == 2 for key in ("TenantId", "UserId")),
            "两组真实管理员的租户 ID 和用户 ID 应各自不同且为正数。")
    owners = {row["Side"]: [str(row["TenantId"]), str(row["UserId"])] for row in rows}
    require(created["TenancyName"].startswith("tenant-audit-") and str(created["tenantId"]) == owners["b"][0],
            "租户服务返回的 B 与 Identity 读取的 B 不符。")
    return created["TenancyName"], owners


def verify(run, database, marker, final):
    tenant_name, owners = read_administrators((run / "tenant-audit-prepare.log").read_text())
    expected_owners = [["Default", *owners["a"]], [tenant_name, *owners["b"]]]
    final_sql = final.read_text()
    calls = {}
    snapshots = [("before", (run / "tenant-audit-sql-before.log").read_text(), [], [])]
    persons, audits = [], []
    for side, outcome in SCENARIOS:
        key = f"{side}-{outcome}"
        log = (run / f"tenant-audit-probe-{key}.log").read_text()
        call = verify_call(database, f"{marker}-{key}", outcome == "rollback", owners[side], log, final_sql)
        calls[key] = call
        persons.extend(call["personRows"])
        audits.append(call["auditRow"])
        sql = (run / f"tenant-audit-sql-{key}.log").read_text()
        snapshots.append((key, sql, persons.copy(), audits.copy()))
    require(len({audit[0] for audit in audits}) == 4, "四笔审计的行 ID 应各自不同。")
    snapshots.append(("final", final_sql, persons, audits))
    for stage, sql, expected_persons, expected_audits in snapshots:
        require(sql_rows(sql, "DATABASE") == [[database]] and sql_rows(sql, "ADMIN") == [owners["a"]]
                and sorted(sql_rows(sql, "OWNER")) == sorted(expected_owners),
                f"{stage} 独立 SQL 的共享库或两组管理员身份不符。")
        require(sql_rows(sql, "PERSON") == expected_persons and sql_rows(sql, "AUDIT") == expected_audits,
                f"{stage} 的业务行或审计行与本轮调用历史不符。")
    return dict(database=database, tenantB=tenant_name, administrators=owners, calls=calls)


def swap_failed_owner(snapshot, tag, source, replacement):
    lines = snapshot.splitlines(keepends=True)
    matches = 0
    for i, line in enumerate(lines):
        fields = line.split("|")
        if fields[0] == "AUDIT" and json.loads(fields[6]) == {"marker": tag, "fail": True}:
            require(fields[2:4] == source, f"{tag} 的反例原件身份不符。")
            fields[2:4] = replacement
            lines[i] = "|".join(fields)
            matches += 1
    require(matches == 1, f"反例应仅更换一条 {tag} 失败审计的身份。")
    return "".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("database")
    parser.add_argument("marker")
    parser.add_argument("final", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.run, args.database, args.marker, args.final), ensure_ascii=False))
    except ValueError as error:
        parser.exit(1, f"{error}\n")

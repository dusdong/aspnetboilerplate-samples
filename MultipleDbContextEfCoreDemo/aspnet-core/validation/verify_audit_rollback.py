"""核对 Default 单库中两次受审写入的事务、调用方与独立 SQL 回执。"""

import argparse
import json
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sql_rows(snapshot, kind):
    return [line.split("|")[1:] for line in snapshot.splitlines() if line.startswith(kind + "|")]


def verify_call(database, tag, failed, owner, log, snapshot):
    events = [json.loads(line) for line in log.splitlines() if line.startswith('{"observation":')]
    def one(name):
        rows = [event["data"] for event in events if event["observation"] == name]
        require(len(rows) == 1, f"{tag} 需要一次 {name}，实得 {len(rows)} 次。")
        return rows[0]

    session = one("rollback-session")
    require([str(session["tenantId"]), str(session["userId"])] == owner
            and session["database"] == database and session["marker"] == tag
            and session["service"] == "AuditedPersonService" and session["method"] == "WriteAsync"
            and session["store"] == "Abp.Auditing.AuditingStore", f"{tag} 调用会话、服务、方法或存储类型不符。")
    inside = one("person-in-transaction")
    require(inside["database"] == database and inside["id"] > 0 and inside["marker"] == tag
            and inside["count"] == 1 and inside["transaction"] and inside["unit"],
            f"{tag} 缺少按本次 ID 和标记取得的一条事务内记录。")
    names = [event["observation"] for event in events]
    outcomes = [name for name in names if name in ("caller-return", "caller-exception")]
    require(len(outcomes) == 1, f"{tag} 需要唯一调用方终态，实得 {outcomes}。")
    if failed:
        caller = one("caller-exception")
        require(caller == {"marker": tag, "message": tag, "type": "ExpectedAuditRollback"},
                f"{tag} 的调用方异常类型或标记不符。")
    else:
        caller = one("caller-return")
        require(caller == {"marker": tag, "id": inside["id"]}, f"{tag} 的调用方返回值不符。")
    terminal = outcomes[0]
    require(names.index("person-in-transaction") < names.index(terminal),
            f"{tag} 的 person-in-transaction 晚于 {terminal}。")
    persons = [row for row in sql_rows(snapshot, "PERSON") if row[1] == tag]
    require(persons == ([] if failed else [[str(inside["id"]), tag]]),
            f"{tag} 提交或回滚后的 Person 实际行不符：{persons}。")
    audits = [row for row in sql_rows(snapshot, "AUDIT") if tag in row[5]]
    require(len(audits) == 1, f"{tag} 应有一条审计记录，实得 {len(audits)} 条。")
    audit = audits[0]
    require(audit[1:3] == owner,
            f"{tag} 审计身份不符：期望租户 {owner[0]}、用户 {owner[1]}，实际租户 {audit[1]}、用户 {audit[2]}。")
    require(int(audit[0]) > 0 and audit[3:5] == [session["service"], session["method"]]
            and json.loads(audit[5]) == {"marker": tag, "fail": failed}, f"{tag} 审计归属或参数不符。")
    require(audit[6:] == ([tag, "ExpectedAuditRollback: " + tag] if failed else ["<NULL>", "<NULL>"]),
            f"{tag} 审计异常类型、消息或标记不符。")
    return dict(session=session, inTransaction=inside, caller=caller, personRows=persons, auditRow=audit)


def verify(database, marker, before, committed, final, commit_log, rollback_log):
    for stage, snapshot in (("before", before), ("committed", committed), ("final", final)):
        require(sql_rows(snapshot, "DATABASE") == [[database]], f"{stage} 独立 SQL 查询的数据库不符。")
    owners = sql_rows(before, "ADMIN")
    require(len(owners) == 1 and len(owners[0]) == 2, "独立 SQL 未找到唯一的 Default 种子管理员。")
    require(sql_rows(committed, "ADMIN") == owners == sql_rows(final, "ADMIN"), "各阶段的 Default 种子管理员身份不一致。")
    require(not sql_rows(before, "PERSON") and not sql_rows(before, "AUDIT"), "调用前已存在本轮业务行或审计行。")

    report = {}
    for scenario, log, snapshot in (("commit", commit_log, committed), ("rollback", rollback_log, final)):
        failed = scenario == "rollback"
        tag = f"{marker}-{scenario}"
        report[scenario] = verify_call(database, tag, failed, owners[0], log, snapshot)

    require(sql_rows(committed, "PERSON") == report["commit"]["personRows"] == sql_rows(final, "PERSON"),
            "失败调用改变了成功组的业务行，或出现额外业务行。")
    require(sql_rows(committed, "AUDIT") == [report["commit"]["auditRow"]]
            and sql_rows(final, "AUDIT") == [report["commit"]["auditRow"], report["rollback"]["auditRow"]]
            and report["commit"]["auditRow"][0] != report["rollback"]["auditRow"][0],
            "两阶段审计行的 ID、数量或内容不一致。")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("marker")
    for name in ("before", "committed", "final", "commit_log", "rollback_log"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.database, args.marker, args.before.read_text(), args.committed.read_text(),
                            args.final.read_text(), args.commit_log.read_text(), args.rollback_log.read_text()),
                     ensure_ascii=False))

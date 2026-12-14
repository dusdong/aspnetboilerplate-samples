"""用归档快照驱动接续分支，或从本轮原件复核创建后中断的三个阶段。"""
import argparse
import json
from pathlib import Path

from lab import ARCHIVED_EF, CURRENT_EF, read, require
from reconcile import plan
from restore import api_matches, resume_tasks


def branch(root, *, ef_version=ARCHIVED_EF):
    backup = read(root / "backup.json")
    results = []
    for src, dst, count in [("source-final", "after", 0), ("source-resumed", "target-resumed", 1)]:
        report = plan(backup, read(root / (src + ".json")), read(root / (dst + ".json")),
                      ef_version=ef_version)
        writes = []
        resume_tasks(report, lambda task_id: writes.append(["PUT", task_id]),
                     lambda marker, owner: writes.append(["POST", marker, owner]))
        expected = [] if count == 0 else [["POST", backup["database"][0]["name"].removeprefix("STS_") + "-new",
                                           backup["operator"][0]["Id"]]]
        require(report["pending"] == count and writes == expected, f"{dst} 接续调用不符 {writes}")
        results.append(dict(snapshot=dst, pending=count, attempts=writes))
    return results


def verify(root, *, ef_version=ARCHIVED_EF):
    def load(name):
        return read(root / (name + ".json"))

    env, backup, source = load("environment"), load("backup"), load("source")
    run = env["run"]
    owner = backup["operator"][0]["Id"]
    db = "STS_" + run
    target = db + "_restore"
    media = load("media")["backupSet"]
    require(env["database"] == db == media["database_name"] and media["is_copy_only"]
            and media["has_backup_checksums"], "运行与备份不对应")
    plans = []
    for src, dst, name, count in [
        ("source", "before", "plan-before", 2), ("source-resumed", "target-resumed", "plan-resumed", 1),
        ("source-after-create", "target-after-create", "plan-after-create", 0),
        ("source-final", "after", "plan-after", 0),
    ]:
        left, right = load(src), load(dst)
        require(left["tasks"] == source["tasks"] and right["database"][0]["name"] == target, "停写或恢复库不符")
        report = plan(backup, left, right, ef_version=ef_version)
        require(report == load(name) and report["pending"] == count, name + " 接续清单不符")
        plans.append(report)
    old, new = plans[-1]["items"]
    updated = load("update-committed")
    witness = load("create-committed")
    require(updated["database"] == witness["database"] == load("after")["database"]
            and updated["tasks"] == [old["target"]], "更新中断点应只有已完成的旧任务")
    require(witness["tasks"] == load("target-after-create")["tasks"] == load("after")["tasks"]
            == [old["target"], new["target"]], "创建见证、第三段及终态的任务行或实得 ID 不符")
    old_id, new_id = old["target"]["Id"], new["target"]["Id"]
    require(old_id == backup["tasks"][0]["Id"], "旧 ID 与备份不符")

    hosts = [h for h in env["processes"] if h["entry"] == "Web.Host" and h["database"] == target]
    require([h["stage"] for h in hosts] == ["update", "create", "resume"]
            and len({h["hostPid"] for h in hosts}) == 3
            and all(h["mode"] == "original" and h["exit"] == 0 for h in hosts), "三段原版 Host 次序或身份不符")
    http = [h for h in load("http") if h["database"] == target]
    task = "/api/services/app/Task/"
    auth, session = "/api/TokenAuth/Authenticate", "/api/services/app/Session/GetCurrentLoginInformations"
    get = task + "GetTasks?State=0"
    traces = [
        [("POST", auth), ("GET", session), ("GET", get), ("PUT", task + "UpdateTask")],
        [("POST", auth), ("GET", session), ("POST", task + "CreateTask")],
        [("POST", auth), ("GET", session), ("GET", get)],
    ]
    require(len(http) == sum(map(len, traces)), "恢复库 HTTP 记录数不符")
    offset = 0
    for host, trace in zip(hosts, traces):
        rows = http[offset:offset + len(trace)]
        offset += len(trace)
        require([(r["method"], r["path"]) for r in rows] == trace
                and all(r["hostPid"] == host["hostPid"] and r["stage"] == host["stage"]
                        and r["mode"] == "original" and r["status"] == 200 for r in rows),
                host["stage"] + " 登录、读写或中断次序不符")
        require(rows[0]["userId"] == rows[1]["userId"] == owner and rows[1]["tenantId"] is None
                and rows[1]["userName"] == backup["operator"][0]["UserName"], "重启登录账号不符")
    api_matches(http[-1]["result"]["tasks"], witness["tasks"])
    attempts = load("task-attempts")
    writes = [r for r in http if r["path"].startswith(task) and r["method"] != "GET"]
    require(len(attempts) == len(writes) == 2, "恢复侧发送尝试或写入回执数不符")
    for n, (sent, response, item, body) in enumerate(zip(attempts, writes, (old, new),
            ({"id": old_id, "state": 2}, {"description": new["marker"], "assignedUserId": owner})), 1):
        require(sent["attempt"] == n and sent["marker"] == item["marker"] and sent["request"] == body
                and all(sent[k] == response[k] for k in ("attempt", "hostPid", "stage", "database", "method", "path", "request")),
                f"发送尝试 {n} 与对应任务或响应不符")
    return dict(run=run, backupSet=media["backup_set_uuid"], pending=[r["pending"] for r in plans],
                stages=[h["stage"] for h in hosts], hostPids=[h["hostPid"] for h in hosts],
                writes=[dict(stage=r["stage"], method=r["method"], status=r["status"]) for r in writes],
                resumeAttempts=sum(a["stage"] == "resume" for a in attempts), sourceFrozen=True,
                pairs=[dict(marker=i["marker"], sourceId=i["source"]["Id"], targetId=i["target"]["Id"])
                       for i in (old, new)], committedNewId=new_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["branch", "receipt"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--ef-version", choices=(ARCHIVED_EF, CURRENT_EF), default=ARCHIVED_EF,
                        help="历史快照默认按 10.0.15 回放，新批须指定 10.0.16")
    args = parser.parse_args()
    try:
        result = (branch if args.mode == "branch" else verify)(args.directory, ef_version=args.ef_version)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")

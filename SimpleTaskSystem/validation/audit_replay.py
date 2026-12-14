"""离线核对 SimpleTaskSystem 的同库升级和两笔中文长参数。"""
import argparse
import json
import sys
from pathlib import Path
from lab import ARCHIVED_EF, CURRENT_EF, read, require, upgraded

SERVICE = "SimpleTaskSystem.Tasks.TaskAppService"


def units(value):
    return len(value.encode("utf-16-le")) // 2


def unique(rows, marker, what):
    require(len(rows) == 1, f"{marker} {what} 行数 {len(rows)}")
    return rows[0]


def task_receipts(http, database, run, owner_id):
    """先定位两笔正式创建，再核对用于读回的同轮查询。"""
    descriptions = {}
    positions = []
    for n in (4096, 4097):
        marker = f"{run}-{n}"
        position, created = unique([
            (i, row) for i, row in enumerate(http)
            if row["path"] == "/api/services/app/Task/CreateTask" and marker in row["request"]["description"]
        ], marker, "HTTP 创建")
        require(created["mode"] == "observed" and created["database"] == database
                and created["method"] == "POST" and created["status"] == 200 and created["result"] is None
                and created["request"]["assignedUserId"] == owner_id, marker + " 业务创建不符")
        positions.append(position)
        descriptions[n] = created["request"]["description"]
    require(positions[0] != positions[1], "两笔正式创建使用了同一回执")

    path = "/api/services/app/Task/GetTasks"
    reads = [(i, row) for i, row in enumerate(http)
             if row["mode"] == "observed" and row["path"].partition("?")[0].endswith("/GetTasks")]
    require(reads, f"缺少观察版 Host 的 GetTasks 查询，期望 {path}?State=0")
    position, query = reads[-1]
    require(position > max(positions), "GetTasks 顺序不符，期望在两笔正式创建之后，实际在创建完成之前")
    endpoint, _, filters = query["path"].partition("?")
    for field, expected, actual in [
        ("数据库", database, query["database"]), ("状态", 200, query["status"]),
        ("方法", "GET", query["method"]), ("路径", path, endpoint), ("筛选", "State=0", filters),
    ]:
        require(actual == expected, f"GetTasks {field}不符，期望 {expected}，实际 {actual}")
    return descriptions, query["result"]["tasks"]


def replay(folder, sql_rows, *, ef_version=ARCHIVED_EF):
    before, migrated, final = [read(folder / (key + ".json")) for key in ("legacy", "upgraded", "final")]
    upgraded(before, migrated, ef_version=ef_version)
    legacy = read(folder / "legacy-audit.json")
    require(len(legacy) == 1 and legacy == read(folder / "retained-audit.json"), "迁移前后审计原行不同")
    run = final["database"][0]["name"].removeprefix("STS_")
    owner, = final["operator"]
    identity = {"ServiceName": SERVICE, "MethodName": "CreateTask", "TenantId": owner["TenantId"], "UserId": owner["Id"]}
    require(all(legacy[0][k] == v for k, v in identity.items()) and run + "-short" in legacy[0]["Parameters"],
            "原审计标记或身份不符")
    require(final["database"] == before["database"] and final["migrations"] == migrated["migrations"],
            "边界实测数据库身份不符")
    server = [json.loads(line) for line in (folder / "server.jsonl").read_text().splitlines()]
    descriptions, tasks = task_receipts(read(folder / "http.json"), final["database"][0]["name"], run, owner["Id"])
    absent = read(folder / "absent.json")
    output = []
    for n in [4096, 4097]:
        marker = f"{run}-{n}"
        require(absent[marker] == {"tasks": [], "audits": []}, marker + " 创建前有历史记录")
        desc = descriptions[n]
        task = unique([t for t in tasks if marker in t["description"]], marker, "GetTasks")
        dbtask = unique([t for t in final["tasks"] if marker in t["Description"]], marker, "AppTasks")
        require(task["id"] == dbtask["Id"] and task["description"] == dbtask["Description"] == desc
                and task["assignedUserId"] == dbtask["AssignedUserId"] == owner["Id"], marker + " 业务全文或归属不符")
        info = unique([i for i in server if marker in i["Parameters"]], marker, "持久化前原文")
        row = unique([r for r in sql_rows if marker in r["Parameters"]], marker, "SQL 审计")
        require(row["Exception"] is None, marker + " 成功审计记录了异常")
        require(all(row[k] == info[k] == v for k, v in identity.items()), marker + " 审计身份不符")
        raw = info["Parameters"]
        dto = {k.lower(): v for k, v in json.loads(raw)["input"].items()}
        require(dto["description"] == desc and dto["assigneduserid"] == owner["Id"], marker + " 服务端 DTO 不符")
        require(units(raw) == n, f"{marker} 原文为 {units(raw)} 单元")
        prefix = raw.encode("utf-16-le")[:4093*2].decode("utf-16-le")
        preserved = "汉" if "汉" in prefix else "\\u6c49"
        offset = prefix.lower().find(preserved)
        require(offset >= 0, marker + " 保留前缀缺汉字")
        expected = raw if n == 4096 else prefix + "..."
        require(row["bytes"] == 8192 and units(row["Parameters"]) == 4096, marker + " SQL 字节数不符")
        require(row["Parameters"] == expected, marker + " 审计全文差异")
        output.append({"marker": marker, "taskId": task["id"], "auditId": row["Id"], **identity,
                       "inputUnits": n, "storedUnits": units(expected), "dataLength": row["bytes"],
                       "descriptionUnits": units(desc), "chineseOffsetUnits": units(prefix[:offset]),
                       "storage": "全文" if n == 4096 else "前 4093 单元加 ..."})
    require(len({x["auditId"] for x in output}) == len({x["taskId"] for x in output}) == 2, "两笔 ID 重复")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sql", type=Path, help="指定独立 SQL 读数副本")
    parser.add_argument("--ef-version", choices=(ARCHIVED_EF, CURRENT_EF), default=ARCHIVED_EF,
                        help="默认核对历史归档，当前采集需显式指定 EF Core 版本")
    args = parser.parse_args()
    try:
        rows = read(args.sql or args.folder / "audit-rows.json")
        print(json.dumps(replay(args.folder, rows, ef_version=args.ef_version), indent=2, ensure_ascii=False))
    except (ValueError, KeyError, IndexError) as exc:
        sys.exit(str(exc))

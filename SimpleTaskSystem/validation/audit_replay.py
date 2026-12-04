"""离线核对 SimpleTaskSystem 的同库升级和两笔中文长参数。"""
import argparse
import json
import sys
from pathlib import Path
from lab import read, require, upgraded

SERVICE = "SimpleTaskSystem.Tasks.TaskAppService"


def units(value):
    return len(value.encode("utf-16-le")) // 2


def unique(rows, marker, what):
    require(len(rows) == 1, f"{marker} {what} 行数 {len(rows)}")
    return rows[0]


def replay(folder, sql_rows):
    before, migrated, final = [read(folder / (key + ".json")) for key in ("legacy", "upgraded", "final")]
    upgraded(before, migrated)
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
    http = read(folder / "http.json")
    reads = [h for h in http if h["mode"] == "observed" and "GetTasks?" in h["path"]]
    tasks = reads[-1]["result"]["tasks"]
    absent = read(folder / "absent.json")
    output = []
    for n in [4096, 4097]:
        marker = f"{run}-{n}"
        require(absent[marker] == {"tasks": [], "audits": []}, marker + " 创建前有历史记录")
        created = unique([h for h in http if h["path"].endswith("/CreateTask")
                          and marker in h["request"]["description"]], marker, "HTTP 创建")
        desc = created["request"]["description"]
        require(created["mode"] == "observed" and created["database"] == final["database"][0]["name"]
                and created["status"] == 200 and created["result"] is None
                and created["request"]["assignedUserId"] == owner["Id"], marker + " 业务创建不符")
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
    args = parser.parse_args()
    try:
        print(json.dumps(replay(args.folder, read(args.sql or args.folder / "audit-rows.json")),
                         indent=2, ensure_ascii=False))
    except (ValueError, KeyError, IndexError) as exc:
        sys.exit(str(exc))

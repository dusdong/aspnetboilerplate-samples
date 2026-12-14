"""生成恢复任务清单；直接调用只读取三个 SQL 快照。"""
import argparse
import json
from pathlib import Path
from lab import ARCHIVED_EF, CURRENT_EF, original, read, require, upgraded


def file_records(snapshot, label):
    files = snapshot.get("files")
    require(isinstance(files, list) and files, f"{label} files 缺少文件清单（ROWS、LOG）")
    records = {}
    for number, item in enumerate(files, 1):
        require(isinstance(item, dict), f"{label} 第 {number} 项缺少文件记录")
        name = item.get("name")
        require(isinstance(name, str) and name.strip(), f"{label} 第 {number} 项缺少逻辑文件名")
        require(name not in records, f"{label} 重复逻辑文件名 {name}")
        kind, path = item.get("type_desc"), item.get("physical_name")
        require(kind in ("ROWS", "LOG"), f"{label} {name} 文件类型 {kind!r}，期望 ROWS 或 LOG")
        require(isinstance(path, str) and path.strip(), f"{label} {name} 缺少非空物理路径")
        records[name] = (kind, path)
    return records


def check_files(backup, source, target):
    expected = file_records(backup, "备份快照")
    for kind in ("ROWS", "LOG"):
        require(any(t == kind for t, _ in expected.values()), f"备份快照缺少 {kind} 文件")
    paths = []
    for snapshot, label in ((source, "升级库"), (target, "恢复库")):
        actual = file_records(snapshot, label)
        missing = [f"{name} ({expected[name][0]})" for name in sorted(expected.keys() - actual.keys())]
        extra = sorted(actual.keys() - expected.keys())
        require(not (missing or extra), f"{label} 逻辑文件名不符，缺少 {missing}，多出 {extra}")
        for name, (kind, _) in expected.items():
            require(actual[name][0] == kind, f"{label} {name} 类型不符，期望 {kind}，实际 {actual[name][0]}")
        paths.append({path for _, path in actual.values()})
    overlap = paths[0] & paths[1]
    require(not overlap, f"升级库与恢复库物理路径重合 {sorted(overlap)}")


def plan(backup, source, target, *, ef_version=CURRENT_EF):
    upgraded(backup, source, ef_version=ef_version)
    original(target)
    src, dst = source["database"][0], target["database"][0]
    require(dst["name"] == src["name"] + "_restore" and dst["guid"] != src["guid"]
            and dst["family"] == src["family"], "恢复库名称或数据库身份不符")
    check_files(backup, source, target)
    require(target["migrations"] == backup["migrations"], "恢复库迁移明细不符")
    require(len(backup["operator"]) == 1 and source["operator"] == target["operator"] == backup["operator"],
            "两端操作账号不对应")
    owner = backup["operator"][0]["Id"]
    prefix = src["name"].removeprefix("STS_")
    old, new = prefix + "-old", prefix + "-new"
    require(len(backup["tasks"]) == 1, "备份应只有一笔任务")
    seed = backup["tasks"][0]
    require((seed["Description"], seed["State"], seed["AssignedUserId"]) == (old, 1, owner), "备份任务不符")
    result = []
    for marker, state in [(old, 2), (new, 1)]:
        source_rows = [r for r in source["tasks"] if marker in r["Description"]]
        target_rows = [r for r in target["tasks"] if marker in r["Description"]]
        require(len(source_rows) == 1 and len(target_rows) <= 1, marker + " 标记重复或来源缺行")
        row = source_rows[0]
        require((row["Description"], row["State"], row["AssignedUserId"]) == (marker, state, owner),
                marker + " 升级侧业务值不符")
        actual = target_rows[0] if target_rows else None
        if marker == old:
            require(actual and actual["Id"] == row["Id"] == seed["Id"], marker + " 备份 ID 不对应")
        action = "一致"
        if actual is None:
            action = "创建"
        else:
            require(actual["Description"] == marker and actual["AssignedUserId"] == owner,
                    marker + " 描述或指派人不对应")
            if actual["State"] != state:
                require(marker == old and actual["State"] == 1, marker + " 恢复任务状态不符")
                action = "更新"
        result.append({"marker": marker, "source": row, "target": actual, "action": action})
    logins = {}
    for snap in [source, target]:
        count = len(backup["logins"])
        require(snap["logins"][:count] == backup["logins"], "备份前登录历史不符")
        logins[snap["database"][0]["name"]] = snap["logins"][count:]
    return {"source": src, "target": dst, "items": result, "loginsAfterBackup": logins,
            "pending": sum(i["action"] != "一致" for i in result)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["backup", "source", "target"]:
        parser.add_argument(name, type=Path)
    parser.add_argument("--ef-version", choices=(ARCHIVED_EF, CURRENT_EF), default=ARCHIVED_EF,
                        help="历史快照默认按 10.0.15 回放，新批须指定 10.0.16")
    args = parser.parse_args()
    try:
        result = plan(read(args.backup), read(args.source), read(args.target), ef_version=args.ef_version)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))

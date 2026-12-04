"""生成恢复任务清单；直接调用只读取三个 SQL 快照。"""
import argparse
import json
from pathlib import Path
from lab import original, read, require, upgraded


def plan(backup, source, target):
    upgraded(backup, source)
    original(target)
    src, dst = source["database"][0], target["database"][0]
    require(dst["name"] == src["name"] + "_restore" and dst["guid"] != src["guid"]
            and dst["family"] == src["family"], "恢复库名称或数据库身份不符")
    require(set(f["physical_name"] for f in source["files"]).isdisjoint(
            f["physical_name"] for f in target["files"]), "恢复库物理文件重复")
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
    args = parser.parse_args()
    print(json.dumps(plan(read(args.backup), read(args.source), read(args.target)), indent=2, ensure_ascii=False))

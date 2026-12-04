"""将两次成功调用与来自独立 SQL 连接的审计记录对账。"""

import argparse
import json
from pathlib import Path


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify(database, marker, probe, before, after, *, chinese=False):
    events = [json.loads(line) for line in probe.splitlines() if line.startswith('{"observation":')]
    session, = [event["data"] for event in events if event["observation"] == "audit-session"]
    check(session["database"] == database and session["store"] == "Abp.Auditing.AuditingStore",
          "审计调用所在库或存储类型不符。")
    service, method = "AuditParameterService", "EchoAsync"
    check((session["service"], session["method"]) == (service, method), "审计目标服务或方法不符。")
    owner = [str(session[key]) for key in ("tenantId", "userId")]
    for sql in (before, after):
        check([line for line in sql.splitlines() if line.startswith("COLUMN|")] ==
              [f"COLUMN|{database}|nvarchar|2048"], "Default.Parameters 的库名、类型或字节上限不符。")
        check([line for line in sql.splitlines() if line.startswith("ADMIN|")] ==
              ["ADMIN|" + "|".join(owner)], "种子管理员身份与调用会话不符。")

    check(not any(line.startswith("ROW|") for line in before.splitlines()), "调用前已有本次标记的审计行。")
    rows = [line.split("|", 7)[1:] for line in after.splitlines() if line.startswith("ROW|")]
    inputs = [e["data"] for e in events if e["observation"] == "audit-input"]
    results = [e["data"] for e in events if e["observation"] == "audit-result"]
    check(len(inputs) == len(results) == 2, "需要两次代理调用的输入与业务结果。")
    checked = []
    for size, item, result in zip((1024, 1025), inputs, results):
        tag = f"{marker}-{size}"
        original = item["serialized"]
        encoded = original.encode("utf-16-le")
        check(item["tag"] == result["tag"] == tag and item["length"] == len(encoded) // 2 == size
              and (chinese or original.isascii()), f"{tag} 输入长度或标记不符。")
        check(result["result"].startswith(tag) and json.loads(original) == {"value": result["result"]},
              f"{tag} 业务返回值与审计原文不符。")
        matches = [row for row in rows if tag in row[-1]]
        check(len(matches) == 1, f"{tag} 应读回一条审计记录，实得 {len(matches)} 条。")
        row, = matches
        prefix = encoded[:1021 * 2].decode("utf-16-le")
        expected = original if size == 1024 else prefix + "..."
        if chinese:
            check("中" in result["result"], f"{tag} 业务值缺少本次约定的汉字。")
            representation = "中" if "中" in prefix else r"\u4e2d"
            index = prefix.lower().find(representation)
            check(index >= 0, f"{tag} 保留前缀中缺少汉字或完整转义。")
        check(row[1:5] == [*owner, service, method], f"{tag} 用户、租户、服务或方法不符。")
        check(row[5] == "2048", f"{tag} 存储字节数不符，实得 {row[5]}。")
        check(row[6] == expected, f"{tag} 存储参数全文不符。")
        checked.append(dict(tag=tag, id=int(row[0]), serialized=original, result=result["result"],
                            parameters=row[6], storedBytes=int(row[5]), beforeRows=0, afterRows=1))
        if chinese:
            checked[-1].update(utf16Units=size, representation=prefix[index:index + len(representation)],
                               offsetUtf16=len(prefix[:index].encode("utf-16-le")) // 2)
    check(len(rows) == 2 and len({row["id"] for row in checked}) == 2, "两次调用应对应两条不同的审计行。")
    return {"session": session, "column": "nvarchar(1024)", "calls": checked}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chinese", action="store_true")
    parser.add_argument("database")
    parser.add_argument("marker")
    for name in ("probe", "before", "after"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.database, args.marker, args.probe.read_text(),
                            args.before.read_text(), args.after.read_text(), chinese=args.chinese), ensure_ascii=False))

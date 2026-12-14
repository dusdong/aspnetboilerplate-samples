"""在独立升级库采集审计边界原件，然后用该轮 SQL 副本验证等长错文。"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from audit_replay import SERVICE, replay, units
from lab import CURRENT_EF, Lab, original, read, require, upgraded, write


def audit_rows(lab, marker, all_columns=False):
    fields = "*" if all_columns else "Id, TenantId, UserId, ServiceName, MethodName, Parameters, Exception"
    return lab.query(lab.db, f"""SELECT {fields}, DATALENGTH(Parameters) bytes FROM AbpAuditLogs
        WHERE CHARINDEX(N'{marker}', Parameters)>0 AND ServiceName=N'{SERVICE}' AND MethodName=N'CreateTask'
        ORDER BY Id""")


def collect(lab):
    lab.migrate("original")
    short = lab.run + "-short"
    with lab.host("original", lab.db):
        owner = lab.login()
        lab.create(short, owner)
    before = lab.snapshot(lab.db, "legacy")
    original(before)
    legacy = audit_rows(lab, short, True)
    write(lab.out / "legacy-audit.json", legacy)
    require(len(legacy) == 1 and legacy[0]["UserId"] == owner and legacy[0]["TenantId"] is None, "旧审计不唯一或归属不符")
    lab.migrate("r5")
    migrated = lab.snapshot(lab.db, "upgraded")
    retained = audit_rows(lab, short, True)
    write(lab.out / "retained-audit.json", retained)
    upgraded(before, migrated, ef_version=CURRENT_EF)
    require(legacy == retained, "迁移改变审计原行")
    markers = [f"{lab.run}-{n}" for n in (4096, 4097)]
    with lab.host("observed", lab.db):
        require(lab.login() == owner, "升级后的账号身份不符")
        empty = {m: {"tasks": lab.query(lab.db, f"SELECT Id FROM AppTasks WHERE CHARINDEX(N'{m}',Description)>0"),
                     "audits": audit_rows(lab, m)} for m in markers}
        write(lab.out / "absent.json", empty)
        require(not any(v for rows in empty.values() for v in rows.values()), "边界标记已存在")
        probe = lab.run + "-size汉"
        lab.create(probe, owner)
        observed, = (lab.out / "server.jsonl").read_text().splitlines()
        raw = json.loads(observed)["Parameters"]
        for n, marker in zip((4096, 4097), markers):
            desc = marker + "汉"
            fill = n - units(raw) - (units(desc) - units(probe))
            lab.create(desc + "x" * fill, owner)
        lab.tasks()
    lab.snapshot(lab.db, "final")
    rows = [r for marker in markers for r in audit_rows(lab, marker)]
    write(lab.out / "audit-rows.json", rows)
    write(lab.out / "http.json", lab.http)
    write(lab.out / "report.json", replay(lab.out, rows, ef_version=CURRENT_EF))


def check_copies(out):
    rows = read(out / "audit-rows.json")
    live = read(out / "report.json")
    script = [sys.executable, "-B", str(Path(__file__).with_name("audit_replay.py")), str(out),
              "--ef-version", CURRENT_EF]
    normal = subprocess.run(script, capture_output=True, text=True)
    require(normal.returncode == 0 and json.loads(normal.stdout) == live, "现场与离线报告不符")
    long_marker = live[1]["marker"]
    row, = [r for r in rows if long_marker in r["Parameters"]]
    original_text = row["Parameters"]
    altered = original_text.replace("汉", "字", 1)
    if altered == original_text:
        index = original_text.lower().index("\\u6c49")
        altered = original_text[:index] + "\\u5b57" + original_text[index+6:]
    require(long_marker in altered and altered.endswith("...") and units(original_text) == units(altered),
            "反例改变长度、标记或后缀")
    row["Parameters"] = altered
    bad_path = out / "wrong-text.json"
    write(bad_path, rows)
    negative = subprocess.run([*script, "--sql", str(bad_path)], capture_output=True, text=True)
    write(out / "replay.json", {"normalExit": normal.returncode, "normalReport": json.loads(normal.stdout),
                                "wrongTextExit": negative.returncode, "diagnostic": negative.stderr.strip()})
    require(negative.returncode == 1 and negative.stderr.strip() == long_marker + " 审计全文差异", "反例诊断不符")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(mode=0o700)
    with Lab("audit", args.build, args.out.resolve()).start() as lab:
        collect(lab)
    check_copies(lab.out)
    print("历史审计保留；两笔 SQL 实测与重放一致，等长错文已拒绝")

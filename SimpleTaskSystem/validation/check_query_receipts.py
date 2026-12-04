"""核对正式回执摘要，并通过实际命令重放升级审计的正反例。"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from lab import read, require, write

EXPECTED_CASES = ("归档两笔", "错误数据库", "HTTP 500", "错误方法", "错误筛选", "提前读回", "SQL 等长错文")


def check(folder):
    started = time.perf_counter()
    manifest = (folder / "SHA256SUMS").read_bytes()
    originals = set()
    for line in manifest.decode().splitlines():
        expected, name = line.split("  ", 1)
        require(name == Path(name).name and name not in originals, f"清单文件名无效 {name}")
        actual = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        require(actual == expected, f"{name} SHA-256 不符")
        originals.add(name)
    require(originals == {p.name for p in folder.glob("*.json*")} and len(originals) == 14,
            "需要归档清单中的 14 份原件")

    original = read(folder / "http.json")
    database = read(folder / "final.json")["database"][0]["name"]
    path = "/api/services/app/Task/GetTasks"
    query, = [i for i, h in enumerate(original) if h["mode"] == "observed" and h["path"] == path + "?State=0"]
    marker = database.removeprefix("STS_") + "-4097"
    second, = [i for i, h in enumerate(original) if h["path"].endswith("/CreateTask")
               and marker in h["request"]["description"]]
    report = read(folder / "report.json")
    cases = []

    def invoke(name, inputs, diagnostic="", extra=()):
        command = [sys.executable, "-E", "-S", "-B", str(Path(__file__).with_name("audit_replay.py")),
                   str(inputs), *extra]
        start = time.perf_counter()
        result = subprocess.run(command, capture_output=True, text=True)
        elapsed = time.perf_counter() - start
        require(result.returncode == (1 if diagnostic else 0), f"{name} 退出 {result.returncode} {result.stderr}")
        require(result.stderr.strip() == diagnostic, f"{name} 诊断不符 {result.stderr}")
        if diagnostic:
            require(not result.stdout.strip(), name + " 错误输入仍输出报告")
        else:
            require(len(report) == 2 and json.loads(result.stdout) == report, "两笔报告与归档不同")
        cases.append({"case": name, "exit": result.returncode, "stderr": diagnostic,
                      "seconds": round(elapsed, 6)})

    invoke("归档两笔", folder)
    wrong_db = database + "_other"
    for name, key, value, diagnostic in [
        ("错误数据库", "database", wrong_db, f"GetTasks 数据库不符，期望 {database}，实际 {wrong_db}"),
        ("HTTP 500", "status", 500, "GetTasks 状态不符，期望 200，实际 500"),
        ("错误方法", "method", "POST", "GetTasks 方法不符，期望 GET，实际 POST"),
        ("错误筛选", "path", path + "?State=2", "GetTasks 筛选不符，期望 State=0，实际 State=2"),
        ("提前读回", None, None, "GetTasks 顺序不符，期望在两笔正式创建之后，实际在创建完成之前"),
    ]:
        with tempfile.TemporaryDirectory() as temp:
            inputs = Path(temp) / "receipts"
            shutil.copytree(folder, inputs)
            rows = read(inputs / "http.json")
            if key is None:
                rows.insert(second, rows.pop(query))
            else:
                rows[query][key] = value
            write(inputs / "http.json", rows)
            invoke(name, inputs, diagnostic)

    invoke("SQL 等长错文", folder, marker + " 审计全文差异", ["--sql", str(folder / "wrong-text.json")])
    counts = Counter(row["case"] for row in cases)
    issues = [f"缺少 {name}" for name in EXPECTED_CASES if not counts[name]]
    issues.extend(f"重复 {name}（{count} 次）" for name, count in counts.items() if count > 1)
    issues.extend(f"清单外 {name}" for name in counts if name not in EXPECTED_CASES)
    require(not issues, "查询七例执行不完整，" + "，".join(issues))
    return {"manifestSha256": hashlib.sha256(manifest).hexdigest(), "verifiedFiles": len(originals),
            "cases": cases, "elapsedSeconds": round(time.perf_counter() - started, 6)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="主仓 simpletasksystem-upgraded-audit 正式回执目录")
    args = parser.parse_args()
    try:
        report = check(args.folder)
    except ValueError as exc:
        sys.exit(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))

"""核对归档摘要，重放三阶段清单，并在临时副本验证文件诊断。"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from lab import read, require, write


STAGES = (
    ("source.json", "before.json", "plan-before.json", 2),
    ("source-resumed.json", "target-resumed.json", "plan-resumed.json", 1),
    ("source-final.json", "after.json", "plan-after.json", 0),
)


def invoke(inputs):
    return subprocess.run([sys.executable, "-E", "-S", "-B", Path(__file__).with_name("reconcile.py"), *inputs],
                          capture_output=True, text=True)


def check(archive):
    entries = {}
    for line in (archive / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        require(hashlib.sha256((archive / name).read_bytes()).hexdigest() == digest, f"{name} SHA-256 不符")
        entries[name] = digest
    reports = []
    for src, dst, report, pending in STAGES:
        names = ["backup.json", src, dst]
        require(all(name in entries for name in [*names, report]), f"{report} 输入或报告缺少归档摘要")
        result = invoke([archive / name for name in names])
        require(result.returncode == 0, result.stderr)
        output = json.loads(result.stdout)
        require(output == read(archive / report) and output["pending"] == pending, f"{report} 与归档不符")
        reports.append(dict(inputs=names, report=report, exit=result.returncode, pending=pending,
                            matchesArchive=True))

    names = ["backup.json", "source-final.json", "after.json"]
    backup, src, dst = [read(archive / name) for name in names]
    data = next(f for f in dst["files"] if f["type_desc"] == "ROWS")
    log = next(f for f in dst["files"] if f["type_desc"] == "LOG")
    source_path = src["files"][0]["physical_name"]

    def replace_data(**fields):
        return [dict(f, **fields) if f == data else f for f in dst["files"]]

    cases = [
        ("恢复库空清单", 2, [], ["恢复库", "缺少文件清单", "ROWS", "LOG"]),
        ("恢复库缺日志", 2, [f for f in dst["files"] if f != log], ["恢复库", "缺少", log["name"], "LOG"]),
        ("升级库缺数据", 1, [f for f in src["files"] if f["type_desc"] != "ROWS"],
         ["升级库", "缺少", data["name"], "ROWS"]),
        ("备份缺数据", 0, [f for f in backup["files"] if f["type_desc"] != "ROWS"], ["备份快照缺少 ROWS"]),
        ("备份缺日志", 0, [f for f in backup["files"] if f["type_desc"] != "LOG"], ["备份快照缺少 LOG"]),
        ("逻辑名不同", 2, replace_data(name=data["name"] + "_other"),
         ["恢复库", "缺少", data["name"] + " (ROWS)", "多出", data["name"] + "_other"]),
        ("文件类型不同", 2, replace_data(type_desc="LOG"), ["恢复库", data["name"], "期望 ROWS，实际 LOG"]),
        ("物理路径缺失", 2, [{k: v for k, v in f.items() if k != "physical_name"} if f == data else f
                       for f in dst["files"]], ["恢复库", data["name"], "缺少非空物理路径"]),
        ("物理路径为空白", 2, replace_data(physical_name=" "), ["恢复库", data["name"], "缺少非空物理路径"]),
        ("跨库路径重合", 2, replace_data(physical_name=source_path), ["升级库与恢复库物理路径重合", source_path]),
    ]
    rejected = []
    with TemporaryDirectory() as temp:
        for case, index, files, expected in cases:
            inputs = [archive / name for name in names]
            changed = Path(temp) / names[index]
            write(changed, dict(read(inputs[index]), files=files))
            inputs[index] = changed
            result = invoke(inputs)
            diagnostic = result.stderr.strip()
            require(result.returncode == 1 and not result.stdout and all(s in diagnostic for s in expected),
                    f"{case} 回执不符，退出 {result.returncode}，诊断 {diagnostic}")
            rejected.append(dict(case=case, input=changed.name, exit=result.returncode, diagnostic=diagnostic,
                                 stdoutBytes=len(result.stdout.encode())))
    return dict(verifiedFiles=len(entries), replayed=reports, rejected=rejected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    try:
        print(json.dumps(check(parser.parse_args().archive), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")

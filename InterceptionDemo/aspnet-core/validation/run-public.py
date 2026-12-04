"""在独立空缓存运行原版与 R5，对账包身份并保留两侧的实际回执。"""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from zipfile import BadZipFile

from verify_interception import verify_identity, write_json

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "InterceptionProbe" / "InterceptionProbe.csproj"
# 两个消费样例核对同一批 NuGet 发行材料，复用已有的清单哈希及源配置。
sys.path.insert(0, str(HERE.parents[2] / "MultipleDbContextEfCoreDemo/aspnet-core/validation"))
from verify_packages import (PUBLIC_EVIDENCE, PUBLIC_MANIFEST,
                             SOURCE, prepare_batch, prepare_public, public_evidence_url, read_public_manifest)


def prepare_config(side, directory, batch):
    config = directory / "NuGet.Config"
    if side == "original":
        config.write_text(f'<configuration><packageSources><clear/><add key="nuget.org" value="{SOURCE}"/>'
                          '</packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>')
        return {}
    if batch:
        proofs = prepare_batch(batch, config)
    else:
        for name in (PUBLIC_MANIFEST, PUBLIC_EVIDENCE):
            with (directory / f"download-{name}.log").open("w", encoding="utf-8") as log:
                subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "2",
                                "--connect-timeout", "12", "--max-time", "45", "--write-out",
                                "%{http_code} %{url_effective}\n", "-o", str(directory / name),
                                public_evidence_url(name)], stdout=log, check=True)
        proofs = prepare_public(read_public_manifest(directory / PUBLIC_MANIFEST), directory / PUBLIC_EVIDENCE, config)
    # 双库 Migrator 另有 Log4Net 直接引用，InterceptionDemo 只消费其余九个 Du 包。
    del proofs["Du.Abp.Castle.Log4Net"]
    return proofs


def run_side(side, directory, batch):
    directory.mkdir()
    stages = dict.fromkeys(("input", "sdk", "runtimes", "restore", "build", "probe", "identity"), "skipped")
    stage = "input"
    status = 1
    try:
        proofs = prepare_config(side, directory, batch)
        with tempfile.TemporaryDirectory(prefix=f"interception-{side}-") as temp:
            work = Path(temp).resolve()
            cache = work / "packages"
            caches = {"NUGET_PACKAGES": cache, "NUGET_HTTP_CACHE_PATH": work / "http-cache",
                      "NUGET_SCRATCH": work / "nuget-scratch", "NUGET_PLUGINS_CACHE_PATH": work / "plugins",
                      "DOTNET_CLI_HOME": work / "dotnet-cli"}
            env = {**os.environ, **{key: str(path) for key, path in caches.items()},
                   "DOTNET_ROLL_FORWARD": "LatestPatch", "DOTNET_NOLOGO": "1",
                   "DOTNET_CLI_UI_LANGUAGE": "en-US"}
            for path in caches.values():
                if path.exists():
                    raise FileExistsError(path)
            write_json(directory / "empty-caches.json", {key: str(path) for key, path in caches.items()})
            write_json(work / "global.json", {"sdk": {"version": "10.0.404", "rollForward": "disable"}})
            shutil.copy2(work / "global.json", directory)
            stages[stage] = 0

            def capture(command):
                with (directory / "commands.log").open("a", encoding="utf-8") as log:
                    print(stage, shlex.join(map(str, command)), sep="\t", file=log)
                with (directory / f"{stage}.log").open("w", encoding="utf-8") as log:
                    subprocess.run(command, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
                stages[stage] = 0

            runtime = os.environ.get("RUNTIME_DOTNET", "dotnet") if side == "original" else "dotnet"
            stage = "sdk"
            capture(["dotnet", "--info"])
            stage = "runtimes"
            capture([runtime, "--list-runtimes"])
            major = "8" if side == "original" else "10"
            runtimes = (directory / "runtimes.log").read_text().splitlines()
            for framework in ("Microsoft.NETCore.App", "Microsoft.AspNetCore.App"):
                if not any(line.startswith(f"{framework} {major}.") for line in runtimes):
                    raise ValueError(f"缺少 {framework} {major} 共享运行时。")
            artifacts = work / "artifacts"
            common = [PROJECT, "--artifacts-path", artifacts, "--disable-build-servers"]
            if side == "r5":
                common += ["-p:R5Sample=true"]
            stage = "restore"
            capture(["dotnet", "restore", *common, "--configfile", directory / "NuGet.Config", "--packages", cache,
                     "--no-http-cache", "--force", "-p:Configuration=Release", "-p:RestoreAdditionalProjectSources=",
                     "-p:RestoreFallbackFolders=", "-p:RestoreAdditionalProjectFallbackFolders=",
                     "-p:DisableImplicitNuGetFallbackFolder=true"])
            for assets in (artifacts / "obj").glob("*/project.assets.json"):
                shutil.copy2(assets, directory / f"{assets.parent.name}.project.assets.json")
            stage = "build"
            capture(["dotnet", "build", *common, "--configuration", "Release", "--no-restore"])
            release = directory / "release"
            shutil.copytree(artifacts / "bin/InterceptionProbe/release", release)
            stage = "probe"
            capture([runtime, release / "InterceptionProbe.dll"])
            stage = "identity"
            verify_identity(side, directory, cache, proofs)
            stages[stage] = 0
        status = 0
    except (OSError, RuntimeError, ValueError, KeyError, BadZipFile, subprocess.CalledProcessError) as exc:
        status = exc.returncode if isinstance(exc, subprocess.CalledProcessError) else 1
        stages[stage] = status
        diagnostic = f"{side} {stage} 失败：{exc}"
        print(diagnostic)
        (directory / "failure.txt").write_text(diagnostic + "\n", encoding="utf-8")
        log = directory / f"{stage}.log"
        if log.exists():
            print("\n".join(log.read_text(errors="replace").splitlines()[-16:]))
    finally:
        probe = directory / "probe.log"
        if probe.exists():
            for line in probe.read_text(errors="replace").splitlines():
                if line.startswith(("environment\t", "case\t", "coverage\t", "assembly\t", "summary\t")):
                    print(f"{side}\t{line}")
        with (directory / "exits.tsv").open("w", encoding="utf-8") as log:
            for name, result in stages.items():
                print(name, result, sep="\t", file=log)
                print(side, name, result, sep="\t")
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="本次新建的回执目录")
    parser.add_argument("--local-batch", type=Path, help="R5 改用已核对的 frozen-10.5.4 冻结批次")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    batch = args.local_batch.resolve() if args.local_batch else None
    results = {side: run_side(side, output / side, batch) for side in ("original", "r5")}
    results["total"] = results["original"] or results["r5"]
    with (output / "summary.tsv").open("w", encoding="utf-8") as log:
        for name, result in results.items():
            print(name, result, sep="\t", file=log)
            print(name, result, sep="\t")
    return results["total"]


if __name__ == "__main__":
    raise SystemExit(main())

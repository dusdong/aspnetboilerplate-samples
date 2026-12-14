"""显式本地预验。固定 Samples 基线和覆盖层，分入口冷还原。"""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .packages import (CORE_REFS, FRAMEWORK, LOGGING_REF, PROVIDER, dependencies_for_asset,
                       digest, inspect_entry, normalized_range, package_inventory,
                       read_json, read_public_manifest, read_shared_runtime_assets, require, write_json)

BASE = "19de4d9f0c2caaeb69af31a52fe3633d37750c15"
SAMPLES = Path(__file__).resolve().parents[1]
REUSE = {"Du.AutoMapper", "Du.AutoMapper.Collection"}
HOST = {"Du.Abp.Web.Common", "Du.Abp.AspNetCore", "Du.Abp.AspNetCore.SignalR"}
JWT = "Microsoft.AspNetCore.Authentication.JwtBearer"
BCL = "Microsoft.Bcl.Cryptography"
ENTRIES = {"simple-host": "SimpleTaskSystem.Web.Host", "simple-migrator": "SimpleTaskSystem.Migrator",
           "db05-probe": "Probe", "db05-migrator": "MultipleDbContextEfCoreDemo.Migrator"}


def topology(role):
    name = "SimpleTaskSystem" if role.startswith("simple-") else "MultipleDbContextEfCoreDemo"
    pins = {name + ".Core": sorted(CORE_REFS)}
    if role == "simple-host":
        pins[name + ".Web.Core"] = ["Du.Abp.AspNetCore", "Du.Abp.ZeroCore", "Du.Abp.AspNetCore.SignalR"]
        pins[name + ".Web.Host"] = [LOGGING_REF]
    else:
        pins[name + ".Migrator"] = [LOGGING_REF]
    return {"entry": ENTRIES[role], "sample": name, "pins": pins,
            "packages": sorted(set(FRAMEWORK) | (HOST if role == "simple-host" else set()))}


def checked(base, row):
    path = base / row["path"]
    require(path.resolve().is_relative_to(base) and digest(path) == row["sha256"], f"{path.name} 字节不符")
    return path


def validate_topology(config, frozen, overlay):
    require(config["mode"] == "local-servicing" and config["samplesCommit"] == overlay["commit"] == BASE
            and config["roles"] == {role: topology(role) for role in ENTRIES}, "Samples 基线或本地拓扑不符")
    version = config["version"]
    require(frozen["mode"] == "local-servicing" and frozen["publicRelease"] is False
            and frozen["version"] == frozen["batch"] == frozen["mapping"]["version"] == version
            and version.startswith("10.6.0-preview.1.servicing.")
            and frozen["source"]["commit"] == config["frameworkCommit"]
            and frozen["source"]["mappingSha256"] == frozen["mapping"]["sha256"] == config["mappingSha256"],
            "框架批次、映射或源提交不符")
    require(set(frozen["packages"]) == set(FRAMEWORK) - REUSE | HOST and set(frozen["reuse"]) == REUSE,
            "框架全量或复用集合不符")
    for role in ENTRIES:
        require(sorted(frozen["roles"][role]) == topology(role)["packages"], f"{role} 子集不符")
    for name, row in (frozen["packages"] | frozen["reuse"]).items():
        require(row["version"] == (FRAMEWORK[name] if name in REUSE else version), f"{name} 混批")
        for dep, pin in row["dependencies"].items():
            if dep.startswith("Du."):
                require(pin == f"[{(frozen['packages'] | frozen['reuse'])[dep]['version']}]", f"{dep} 精确边不符")


def inputs(path, expected):
    require(digest(path) == expected, "本地拓扑清单外部摘要不符")
    config = read_json(path)
    root = Path(config["frozen"]).resolve().parent
    frozen = read_json(checked(root, {"path": config["frozen"], "sha256": config["frozenSha256"]}))
    base = Path(config["allowlist"]).resolve().parent
    overlay = read_json(checked(base, {"path": config["allowlist"], "sha256": config["allowlistSha256"]}))
    validate_topology(config, frozen, overlay)
    mapping = read_json(checked(root, frozen["mapping"]))
    require(mapping["plannedVersion"] == config["version"] and mapping["baseFrameworkCommit"] == config["frameworkCommit"]
            and mapping["candidatePackages"].keys() == frozen["packages"].keys(), "框架映射不符")
    for name, row in (frozen["packages"] | frozen["reuse"]).items():
        with ZipFile(checked(root, row)) as archive:
            spec, = [item for item in archive.namelist() if item.endswith(".nuspec")]
            xml = ET.fromstring(archive.read(spec))
            require(xml.findtext("{*}metadata/{*}id") == name and xml.findtext("{*}metadata/{*}version") == row["version"],
                    f"{name} 包身份不符")
            if name not in REUSE:
                checked(root, row["symbols"])
                edges = dependencies_for_asset(xml, "net10.0")
                require(edges == row["dependencies"] and mapping["candidatePackages"][name]["dependencies"] ==
                        {key: pin for key, pin in edges.items() if key.startswith("Du.")}, f"{name} 依赖映射不符")
    return config, frozen, overlay


def export(work, config, overlay, role, old):
    target = topology(role)
    prefix = target["sample"] + "/aspnet-core/"
    git = ["git", "--no-replace-objects", "-C", str(SAMPLES)]
    objects = subprocess.check_output([*git, "ls-tree", "-rz", BASE, "--", prefix])
    files = {}
    for row in objects.split(b"\0")[:-1]:
        meta, name = row.decode().split("\t", 1)
        mode, kind, oid = meta.split()
        require(kind == "blob" and mode in ("100644", "100755"), "导出仅接受普通文件")
        files[name] = oid
    data = BytesIO(subprocess.check_output([*git, "cat-file", "--batch"], input="".join(
        oid + "\n" for oid in files.values()).encode()))
    for name, oid in files.items():
        found, kind, length = data.readline().decode().split()
        require((found, kind) == (oid, "blob"), "Samples 源对象错位")
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.read(int(length)))
        require(data.read(1) == b"\n", "源对象截断")
    changes = {}
    if not old:
        for name, row in overlay["files"].items():
            if not name.startswith(prefix):
                continue
            path = work / name
            require(path.resolve().is_relative_to(work) and
                    (digest(path) if path.exists() else None) == row["before"], f"{name} 原始摘要不符")
            shutil.copyfile(Path(config["allowlist"]).parent / "overlay" / name, path)
            require(digest(path) == row["after"], f"{name} 覆盖摘要不符")
            changes[name] = row
    source = work / prefix
    pins = {}
    for project, names in target["pins"].items():
        path = source / "src" / project / (project + ".csproj")
        raw = path.read_bytes()
        before = digest(path)
        for name in names:
            pin = f'Include="{name}" Version="[10.5.4]"'.encode()
            require(raw.count(pin) == 1, f"{project} 的 {name} 原引用不符")
            if not old:
                raw = raw.replace(pin, pin.replace(b"10.5.4", config["version"].encode()))
        if project.endswith(".Web.Host") and not old:
            require(BCL.encode() not in raw and raw.count(b"</Project>") == 1, "Host 密码学下限位置不符")
            raw = raw.replace(b"</Project>", f'  <ItemGroup>\n    <PackageReference Include="{BCL}" Version="10.0.16" />\n  </ItemGroup>\n</Project>'.encode())
        require(sha256(raw).hexdigest() == config["pins"][role][project]["before" if old else "after"]
                and before == config["pins"][role][project]["before"], f"{project} 原引用或替换后摘要不符")
        path.write_bytes(raw)
        pins[project] = {"before": before, "after": digest(path), "direct": names}
    write_json(work / "export.json", {"base": BASE, "blobs": files, "overlay": changes, "pins": pins, "old": old})
    return source


def feeds(work, config, frozen, role, old):
    sources = {"framework": work / "framework", "reuse": work / "reuse", "mirror": Path(config["mirror"])}
    for key in ("framework", "reuse"):
        sources[key].mkdir()
    packages = {}
    public = read_public_manifest(Path(config["signedManifest"]))["packages"] if old else {}
    for name in topology(role)["packages"]:
        key = "reuse" if name in REUSE else "framework"
        if old:
            version = public[name]["version"]
            file = Path(config["signedCache"]) / name.lower() / version / f"{name.lower()}.{version}.nupkg"
            expected = public[name]["downloadSha256"]
        else:
            row = frozen["reuse" if key == "reuse" else "packages"][name]
            file = checked(Path(config["frozen"]).parent, row)
            expected, version = row["sha256"], row["version"]
        destination = sources[key] / file.name
        shutil.copyfile(file, destination)
        require(digest(destination) == expected, f"{name} 归档摘要不符")
        packages[name] = {"version": version, "sha256": expected, "source": str(sources[key])}
    xml = ET.Element("configuration")
    feed = ET.SubElement(xml, "packageSources")
    ET.SubElement(feed, "clear")
    mapping = ET.SubElement(xml, "packageSourceMapping")
    for key, folder in sources.items():
        ET.SubElement(feed, "add", key=key, value=str(folder))
        source = ET.SubElement(mapping, "packageSource", key=key)
        names = ["*"] if key == "mirror" else [n for n, r in packages.items() if r["source"] == str(folder)]
        for name in names:
            ET.SubElement(source, "package", pattern=name)
    ET.ElementTree(xml).write(work / "NuGet.Config", encoding="utf-8")
    return packages


def build(work, path, expected, role, dotnet, *, old=False):
    config, frozen, overlay = inputs(path, expected)
    work.mkdir(parents=True)
    shutil.copyfile(path, work / "input.json")
    helpers = Path(__file__).resolve().parent
    write_json(work / "validators.json", {name: digest(helpers / name) for name in
                                         ("__init__.py", "packages.py", "servicing.py", "servicing_sql.py")})
    source = export(work, config, overlay, role, old)
    batch = feeds(work, config, frozen, role, old)
    write_json(work / "batch.json", batch)
    sdk = "10.0.405" if not old and role.startswith("simple-") else "10.0.404"
    write_json(source / "global.json", {"sdk": {"version": sdk, "rollForward": "disable"}})
    entry = ENTRIES[role]
    project = source / ("validation" if entry == "Probe" else "src") / entry / (entry + ".csproj")
    env = {key: str(work / key) for key in ("HOME", "TMPDIR", "DOTNET_CLI_HOME", "NUGET_SCRATCH",
            "NUGET_HTTP_CACHE_PATH", "NUGET_PLUGINS_CACHE_PATH")}
    env["NUGET_PACKAGES"] = str(work / "packages")
    for value in env.values():
        Path(value).mkdir()
    env.update(DOTNET_PROCESSOR_COUNT="2", DOTNET_CLI_TELEMETRY_OPTOUT="1", MSBUILDDISABLENODEREUSE="1",
               DOTNET_NOLOGO="1", DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1")
    write_json(work / "cold.json", env)

    def run(label, *args):
        command = [dotnet, *map(str, args)]
        with (work / (label + ".log")).open("w") as log:
            result = subprocess.run(command, cwd=source, env=os.environ | env, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=360)
        with (work / "commands.jsonl").open("a") as log:
            print(json.dumps(dict(cwd=str(source), command=command, exit=result.returncode)), file=log)
        require(result.returncode == 0, f"{role} {label} 失败")

    run("sdk", "--version")
    require((work / "sdk.log").read_text().strip() == sdk, "SDK 不符")
    run("dotnet-runtimes", "--list-runtimes")
    flags = [project, "-p:R5Sample=true", "-p:R5SampleNet9=false", "-p:Configuration=Release",
             "--disable-build-servers", "-m:1", "-p:UseSharedCompilation=false"]
    run("restore", "restore", *flags, "--configfile", work / "NuGet.Config", "--no-http-cache", "--disable-parallel",
        "-p:RestoreAdditionalProjectSources=", "-p:RestoreFallbackFolders=", "-p:RestoreAdditionalProjectFallbackFolders=")
    publish = work / "publish"
    run("publish", "publish", *flags, "--no-restore", "-o", publish)
    return reconcile(work, role, old)


def reconcile(work, role, old):
    config = read_json(work / "input.json")
    batch = read_json(work / "batch.json")
    target = topology(role)
    entry = target["entry"]
    publish = work / "publish"
    direct = {}
    paths = set()
    for assets in (work / target["sample"]).rglob("project.assets.json"):
        graph = read_json(assets)
        project = graph["project"]["restore"]["projectName"]
        folder = work / "graphs" / project
        folder.mkdir(parents=True)
        shutil.copyfile(assets, folder / assets.name)
        packages = package_inventory(graph, work, batch, source=config["mirror"])
        write_json(folder / "package-inventory.json", packages)
        deps = graph["project"]["frameworks"]["net10.0"].get("dependencies", {})
        pins = {n: normalized_range(row["version"]) for n, row in deps.items()
                if n.lower().startswith(("abp", "du.", "automapper"))}
        version = "10.5.4" if old else config["version"]
        require(pins == {n: f"[{version}]" for n in target["pins"].get(project, [])}, f"{project} 直接引用漂移")
        direct[project] = deps
        if project == entry:
            root, inventory = graph, packages
    write_json(work / "direct.json", direct)
    require(target["pins"].keys() <= direct.keys(), "缺少项目图")
    servicing = "[10.0.15]" if old else "[10.0.16]"
    ef = target["sample"] + ".EntityFrameworkCore"
    for suffix in ("Design", "Tools", "SqlServer"):
        name = "Microsoft.EntityFrameworkCore." + suffix
        require(normalized_range(direct[ef][name]["version"]) == servicing, f"{ef} {name} 直接锁漂移")
    if role.startswith("db05-"):
        runtime = read_json(publish / f"{entry}.deps.json")["libraries"]
        require(not any(k.split("/")[0] in {"Microsoft.EntityFrameworkCore." + suffix
                                           for suffix in ("Design", "Tools", "Analyzers")} for k in runtime),
                "db05 运行图混入 EF 设计工具")
    providers = {n: ("6.1.7" if n.endswith("SqlClient") else "10.0.15") if old else v for n, v in PROVIDER.items()}
    if role == "simple-host":
        require(normalized_range(direct["SimpleTaskSystem.Web.Core"][JWT]["version"]) == servicing,
                "Host 的 JwtBearer 直接锁漂移")
        providers[JWT] = "10.0.15" if old else "10.0.16"
        if old:
            require(BCL not in direct[entry], "历史 Host 不能补下限")
            providers[BCL] = "10.0.2"
        else:
            require(direct[entry][BCL]["version"] == "[10.0.16, )", "BCL 下限不符")
            providers[BCL] = "10.0.16"
    else:
        require(BCL not in inventory and JWT not in inventory, "非 Host 引入 JWT 或 BCL")
    shared = read_shared_runtime_assets(work, shared_version="10.0.15" if old else "10.0.16")
    rows = inspect_entry(work, entry, root, publish, inventory, batch, paths, shared,
                         framework={n: r["version"] for n, r in batch.items()}, providers=providers)
    write_json(work / "assets.json", rows)
    frozen = read_json(Path(config["frozen"]))
    for name, row in rows.items():
        if name in batch and not old:
            record = (frozen["packages"] | frozen["reuse"])[name]
            edges = row["nuspecDependencies"]
            if name in REUSE:
                # 复用清单只登记 Du 边。完整依赖由 inspect_entry 逐条与包内选中组比对。
                edges = {key: pin for key, pin in edges.items() if key.startswith("Du.")}
            require(edges == record["dependencies"], f"{name} 选中依赖组不同")
        if name in providers:
            archive = Path(config["mirror"]) / f"{name.lower()}.{providers[name]}.nupkg"
            require(row["archiveSha256"] == digest(archive), f"{name} 离线源原包不同")
    return publish, rows

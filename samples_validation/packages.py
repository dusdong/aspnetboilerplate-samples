"""核对 R5 包来源、依赖图和程序集资产。"""

from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SOURCE = "https://api.nuget.org/v3/index.json"
PUBLIC_MANIFEST_SHA = "ed808d98bde4e4933b361932e486ce1ceeb1f5d31cf082b40abe84ad194c6911"
FRAMEWORK = {
    "Du.Abp": "10.5.4",
    "Du.Abp.AutoMapper": "10.5.4",
    "Du.Abp.Castle.Log4Net": "10.5.4",
    "Du.Abp.EntityFramework.Common": "10.5.1",
    "Du.Abp.EntityFrameworkCore": "10.5.1",
    "Du.Abp.Zero.Common": "10.5.4",
    "Du.Abp.ZeroCore": "10.5.4",
    "Du.Abp.ZeroCore.EntityFrameworkCore": "10.5.4",
    "Du.AutoMapper": "14.0.1",
    "Du.AutoMapper.Collection": "11.0.1",
}
CORE_REFS = {"Du.Abp.AutoMapper", "Du.Abp.ZeroCore.EntityFrameworkCore"}
LOGGING_REF = "Du.Abp.Castle.Log4Net"
EF_VERSION = "10.0.16"
PROVIDER = {
    **{name: EF_VERSION for name in ("Microsoft.EntityFrameworkCore", "Microsoft.EntityFrameworkCore.Abstractions",
                                     "Microsoft.EntityFrameworkCore.Relational", "Microsoft.EntityFrameworkCore.SqlServer")},
    "Microsoft.Data.SqlClient": "6.1.8",
}
SHARED_FRAMEWORKS = ("Microsoft.NETCore.App", "Microsoft.AspNetCore.App")
SHARED_VERSION = "10.0.15"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def digest(path):
    with path.open("rb") as file:
        return sha256(file.read()).hexdigest()


def normalized_range(value):
    return re.sub(r"^\[([^,]+),\1\]$", r"[\1]", value.replace(" ", ""))


def read_public_manifest(manifest_path):
    require(digest(manifest_path) == PUBLIC_MANIFEST_SHA, "公开签后清单的 SHA-256 不符。")
    return read_json(manifest_path)


def dependencies_for_asset(nuspec, folder):
    block = nuspec.find("{*}metadata/{*}dependencies")
    if block is None:
        return {}
    groups = block.findall("{*}group")
    if groups:
        matching = [group for group in groups if group.get("targetFramework", "").lower() == folder.lower()]
        require(len(matching) == 1, f"包内缺少唯一的 {folder} 依赖组。")
        block = matching[0]
    return {element.attrib["id"]: element.attrib["version"] for element in block.findall("{*}dependency")}


def package_inventory(graph, work, batch_packages, *, source=SOURCE):
    restore = graph["project"]["restore"]
    cache = work / "packages"
    sources = {source, *(row["source"] for row in batch_packages.values())}
    require(set(restore["sources"]) == sources and not restore.get("fallbackFolders")
            and restore["configFilePaths"] == [str(work / "NuGet.Config")]
            and set(graph["packageFolders"]) == {str(cache)} and restore["originalTargetFrameworks"] == ["net10.0"],
            f"{restore['projectName']} 的源、缓存或目标框架不符。")
    packages = {}
    nodes = graph["targets"]["net10.0"]
    require(set(nodes) == set(graph["libraries"]), "还原目标与 libraries 图不一致。")
    for identity, node in nodes.items():
        name, version = identity.split("/")
        if node["type"] == "project":
            continue
        require(name not in packages and node["type"] == "package", f"{identity} 不是唯一包。")
        info = graph["libraries"][identity]
        require(info["type"] == "package" and info["path"] == f"{name.lower()}/{version}",
                f"{identity} 的缓存路径或类型不符。")
        directory = cache / info["path"]
        path = directory / f"{name.lower()}.{version}.nupkg"
        metadata = read_json(directory / ".nupkg.metadata")
        expected_source = batch_packages.get(name, {}).get("source", source)
        require(metadata["source"] == expected_source and metadata["contentHash"] == info["sha512"],
                f"{identity} 缓存元数据来源或内容哈希不符。")
        packages[name] = {"version": version, "archive": str(path), "sha256": digest(path),
                          "metadata": metadata, "target": node}
    for name, row in packages.items():
        for dependency in row["target"].get("dependencies", {}):
            require(dependency in packages, f"{name} 的依赖 {dependency} 缺失。")
    return packages


def selected_runtime_assets(node):
    paths = (*node.get("runtime", {}), *node.get("runtimeTargets", {}), *node.get("native", {}),
             *node.get("resource", {}), *node.get("resources", {}))
    return {Path(asset).name for asset in paths if Path(asset).name != "_._"}


def verify_runtime_dependencies(entry, graph, deps, shared_assets):
    restored = graph["targets"]["net10.0"]
    runtime = deps["targets"][deps["runtimeTarget"]["name"]]
    libraries = deps["libraries"]
    require(set(runtime) == set(libraries), f"{entry} 的运行目标和 libraries 表不符。")

    if entry == "SimpleTaskSystem.Web.Host":
        # PreserveCompilationContext 会在应用根额外登记仅供编译的共享框架引用。
        runtime = runtime.copy()
        root, = [key for key in runtime.keys() - restored.keys() if libraries[key]["type"] == "project"]
        edges = runtime[root]["dependencies"].copy()
        for key in runtime.keys() - restored.keys() - {root}:
            name, version = key.split("/")
            require(libraries[key]["type"] == "referenceassembly" and edges.pop(name) == version
                    and runtime.pop(key) == {"compile": {name.removesuffix(".Reference") + ".dll": {}}, "compileOnly": True},
                    f"{entry} 额外引用不是纯编译资产：{key}")
        runtime[root] = runtime[root] | {"dependencies": edges}
    root, = set(runtime) - set(restored)
    require(root.split("/")[0] == entry and libraries[root]["type"] == "project",
            f"{entry} 的应用节点不符：{root}。")
    resolved = {}
    for identity, node in (restored | {root: {"type": "project"}}).items():
        name, version = identity.split("/")
        require(name not in resolved, f"{entry} 的还原节点 {name} 有多个版本。")
        resolved[name] = version
        if identity in runtime:
            require(node["type"] == libraries[identity]["type"], f"{entry} 的节点 {identity} 类型不符。")

    omitted = {}
    for identity in sorted(set(restored) - set(runtime)):
        node = restored[identity]
        assets = selected_runtime_assets(node)
        require(node["type"] == "package" and assets <= shared_assets.keys(),
                f"{entry} 的运行图缺少 {identity}，资产无共享框架来源：{sorted(assets - shared_assets.keys())}。")
        omitted[identity] = ({"sharedFrameworkAssets": {asset: shared_assets[asset] for asset in sorted(assets)}}
                             if assets else {"reason": "no-runtime-assets"})

    root_packages = graph["project"]["frameworks"]["net10.0"].get("dependencies", {})
    root_projects = graph["project"]["restore"]["frameworks"]["net10.0"]["projectReferences"]
    root_edges = {*root_packages, *(Path(reference).stem for reference in root_projects)}
    report = {}
    for source, node in runtime.items():
        declared = root_edges if source == root else restored[source].get("dependencies", {})
        expected = {}
        projected_out = {}
        for dep in declared:
            require(dep in resolved, f"{entry} 的还原图缺少依赖目标 {source} → {dep}。")
            version = resolved[dep]
            target = f"{dep}/{version}"
            if target in runtime:
                expected[dep] = version
            else:
                projected_out[dep] = target
        observed = node.get("dependencies", {})
        for dep in sorted(set(expected) | set(observed)):
            want, got = expected.get(dep), observed.get(dep)
            require(want == got, f"{entry} 运行依赖边 {source} → {dep} 不符：预期 {want}，实际 {got}。")
        report[source] = {"runtimeDependencies": expected, "omittedDependencies": projected_out}

    return {"nodes": report, "omittedPackages": omitted}


def read_shared_runtime_assets(run, *, shared_version=SHARED_VERSION):
    candidates = {}
    for line in (run / "dotnet-runtimes.log").read_text().splitlines():
        match = re.fullmatch(r"(\S+) (\S+) \[(.+)\]", line)
        if match and match[1] in SHARED_FRAMEWORKS and match[2] == shared_version:
            require(match[1] not in candidates, f"存在多个 {match[1]} {shared_version} 运行时。")
            candidates[match[1]] = Path(match[3]) / shared_version
    require(set(candidates) == set(SHARED_FRAMEWORKS), "缺少用于依赖对账的 .NET 共享框架运行时。")
    shared_assets = {}
    for framework, folder in candidates.items():
        manifest = folder / f"{framework}.deps.json"
        deps = read_json(manifest)
        shutil.copyfile(manifest, run / manifest.name)
        for node in deps["targets"][deps["runtimeTarget"]["name"]].values():
            for asset in selected_runtime_assets(node):
                if (folder / asset).is_file():
                    shared_assets.setdefault(asset, []).append(f"{framework}/{shared_version}")
    return shared_assets


def inspect_entry(run, entry, graph, built, packages, batch_packages, paths, shared_assets, *,
                  framework=FRAMEWORK, providers=PROVIDER):
    deps = read_json(built / f"{entry}.deps.json")
    target = deps["targets"][deps["runtimeTarget"]["name"]]
    reconciled = verify_runtime_dependencies(entry, graph, deps, shared_assets)
    write_json(run / "graphs" / entry / "runtime-dependency-reconciliation.json", reconciled)
    found = {node.split("/")[0]: node.split("/")[1] for node, row in deps["libraries"].items()
             if row["type"] == "package"}

    expected = framework | providers
    require(all(packages[name]["version"] == version == found.get(name) for name, version in expected.items()),
            f"{entry} 的框架及 Provider 版本不符。")
    framework_packages = {name for name in packages if name.lower().startswith(("abp", "du.", "automapper"))}
    require(framework_packages == set(framework), f"{entry} 混入额外框架或映射包：{framework_packages}。")
    rows = {}
    for name, version in expected.items():
        package = packages[name]
        if name in framework:
            require(package["sha256"] == batch_packages[name]["sha256"], f"{name} 固定归档 SHA-256 不符。")
        node = package["target"]
        identity = f"{name}/{version}"
        entry_deps = target[identity]
        dll = (name.removeprefix("Du.") + ".dll")
        specs = {"compile": node.get("compile", {}), "runtime": node.get("runtime", {}),
                 "runtimeTargets": node.get("runtimeTargets", {})}
        require(len(specs["compile"]) == len(specs["runtime"]) == 1, f"{identity} 没有唯一主 DLL。")
        require(all(Path(asset).name == dll for assets in specs.values() for asset in assets)
                and set(specs["runtime"]) == set(entry_deps["runtime"])
                and set(specs["runtimeTargets"]) == set(entry_deps.get("runtimeTargets", {})),
                f"{entry} 的 {identity} 选中 DLL 或 .deps.json 不符。")
        with ZipFile(package["archive"]) as archive:
            nuspec = ET.fromstring(archive.read(next(p for p in archive.namelist() if p.endswith(".nuspec"))))
            group = next(iter(specs["runtime"])).split("/")[-2]
            declared = dependencies_for_asset(nuspec, group)
            chosen = node.get("dependencies", {})
            pruned = {dep: version for dep, version in declared.items() if dep not in chosen}
            limits = graph["project"]["frameworks"]["net10.0"]["packagesToPrune"]
            for dep, version in pruned.items():
                upper = re.fullmatch(r"\(,([0-9.]+)\]", limits.get(dep, ""))
                require(upper and not found.get(dep)
                        and tuple(map(int, version.split("."))) <= tuple(map(int, upper[1].split("."))),
                        f"{entry} 的包声明依赖边 {identity} → {dep} {version} 缺失，且 SDK 未登记该剪枝。")
            require({dep: normalized_range(v) for dep, v in declared.items() if dep not in pruned} ==
                    {dep: normalized_range(v) for dep, v in chosen.items()},
                    f"{entry} 的 {identity} 包内依赖组与还原边不同。")
            selected = {}
            for kind, assets in specs.items():
                for asset in assets:
                    file = Path(package["archive"]).parent / asset
                    blob_sha = sha256(archive.read(asset)).hexdigest()
                    members = batch_packages.get(name, {}).get("signedMembers")
                    if members is not None:
                        require(blob_sha == members.get(asset), f"{identity} 的选中资产与签后证据不同：{asset}。")
                    require(digest(file) == blob_sha, f"{identity} 的选中资产与 ZIP 不同：{asset}。")
                    details = {"kind": kind, "archiveMember": asset, "sha256": blob_sha, "packagePath": str(file)}
                    if kind != "compile":
                        output = built / (asset if kind == "runtimeTargets" else dll)
                        require(digest(output) == blob_sha, f"{entry} 构建产物与 ZIP 不同：{asset}。")
                        details.update(outputPath=str(output), depsMetadata=entry_deps[kind][asset])
                    selected[kind + "|" + asset] = details
                    paths.add(str(file))
        rows[name] = {"identity": identity, "archiveSha256": package["sha256"], "source": package["metadata"]["source"],
                      "nuspecDependencies": declared, "prunedDependencies": pruned,
                      "selectedAssets": selected}
    return rows

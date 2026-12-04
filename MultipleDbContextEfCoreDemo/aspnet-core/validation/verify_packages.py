"""对账 R5 签后或冻结归档、还原资产、入口依赖图与实际程序集。"""

from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SOURCE = "https://api.nuget.org/v3/index.json"
BATCH_SHA = "6b9f93d3d7495f7c3783740034c2fa6c33734099f4024781c57f3b20875138a6"
PUBLIC_EVIDENCE_REF = "cfb78d3f6dda8b209ad1f86193cfabb06c227a0f"
PUBLIC_MANIFEST = "verified-downloads.json"
PUBLIC_EVIDENCE = "package-evidence.json"
PUBLIC_MANIFEST_SHA = "ed808d98bde4e4933b361932e486ce1ceeb1f5d31cf082b40abe84ad194c6911"
PUBLIC_EVIDENCE_SHA = "c681ada0785365c4efd445bfccb71e06316771241f0ceb508c2e6d6648683e68"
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
PROVIDER = {
    **{name: "10.0.15" for name in ("Microsoft.EntityFrameworkCore", "Microsoft.EntityFrameworkCore.Abstractions",
                                     "Microsoft.EntityFrameworkCore.Relational", "Microsoft.EntityFrameworkCore.SqlServer")},
    "Microsoft.Data.SqlClient": "6.1.7",
}
SHARED_FRAMEWORKS = ("Microsoft.NETCore.App", "Microsoft.AspNetCore.App")
SHARED_VERSION = "10.0.15"
REQUIRED_AT_RUNTIME = {"Abp", "Abp.EntityFrameworkCore", "Abp.ZeroCore", "Abp.ZeroCore.EntityFrameworkCore", *PROVIDER}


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


def public_evidence_url(filename):
    return (f"https://raw.githubusercontent.com/dusdong/du.aspnetboilerplate/{PUBLIC_EVIDENCE_REF}"
            f"/docs/maintenance/r5-webhook-public-evidence/{filename}")


def read_public_manifest(manifest_path):
    require(digest(manifest_path) == PUBLIC_MANIFEST_SHA, "公开签后清单的 SHA-256 不符。")
    return read_json(manifest_path)


def prepare_public(manifest, evidence_path, config):
    require(digest(evidence_path) == PUBLIC_EVIDENCE_SHA, "公开逐包证据的 SHA-256 不符。")
    evidence = read_json(evidence_path)
    require(manifest["batchSha256"] == evidence["batchSha256"] == BATCH_SHA
            and manifest["manifestSha256"] == evidence["releaseManifestSha256"]
            and manifest["nugetSource"] == evidence["nugetSource"] == SOURCE
            and evidence["verifiedDownloadsSha256"] == PUBLIC_MANIFEST_SHA,
            "两份公开材料的发行清单、下载源或冻结批次关联不符。")
    rows = {}
    for name, version in FRAMEWORK.items():
        manifest_row = manifest["packages"][name]
        evidence_row = evidence["packages"][name]
        frozen_sha = manifest_row["uploadSha256"] if version == "10.5.4" else manifest_row["downloadSha256"]
        require(manifest_row["version"] == evidence_row["version"] == version
                and manifest_row["downloadSha256"] == evidence_row["downloadSha256"]
                and manifest_row["uploadSha256"] == evidence_row["uploadSha256"]
                and frozen_sha == evidence_row["frozenMainSha256"],
                f"{name} 的版本、签后下载或原冻结摘要不符。")
        rows[name] = {"source": SOURCE, "sha256": manifest_row["downloadSha256"],
                      "signedMembers": evidence_row["signedMembers"]}
    config.write_text(f"""<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="{SOURCE}" />
  </packageSources>
  <fallbackPackageFolders><clear /></fallbackPackageFolders>
</configuration>
""")
    return rows


def prepare_batch(batch, config):
    manifest_path = batch / "manifest.json"
    require(digest(manifest_path) == BATCH_SHA, "本地冻结清单的 SHA-256 不符。")
    manifest = read_json(manifest_path)
    config_xml = ET.Element("configuration")
    sources = ET.SubElement(config_xml, "packageSources")
    ET.SubElement(sources, "clear")
    ET.SubElement(ET.SubElement(config_xml, "fallbackPackageFolders"), "clear")
    mapping = ET.SubElement(config_xml, "packageSourceMapping")
    rows = {}
    for key in ("candidates", "carry"):
        folder = batch / key
        ET.SubElement(sources, "add", key=key, value=str(folder))
        source = ET.SubElement(mapping, "packageSource", key=key)
        for name, version in FRAMEWORK.items():
            main = manifest["packages"][name]["main"]
            path = batch / main["file"]
            if path.parent != folder:
                continue
            require(version == main["version"] and digest(path) == main["sha256"],
                    f"{name} 冻结包的版本或 SHA-256 不符。")
            rows[name] = {"source": str(folder), "sha256": main["sha256"]}
            ET.SubElement(source, "package", pattern=name)
    require(rows.keys() == FRAMEWORK.keys(), "冻结批次缺少样例框架包。")
    ET.SubElement(sources, "add", key="nuget.org", value=SOURCE)
    ET.SubElement(ET.SubElement(mapping, "packageSource", key="nuget.org"), "package", pattern="*")
    ET.indent(config_xml)
    ET.ElementTree(config_xml).write(config, encoding="utf-8", xml_declaration=True)
    return rows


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


def package_inventory(graph, work, batch_packages):
    restore = graph["project"]["restore"]
    cache = work / "packages"
    sources = {SOURCE, *(row["source"] for row in batch_packages.values())}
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
        expected_source = batch_packages.get(name, {}).get("source", SOURCE)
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


def read_shared_runtime_assets(run):
    candidates = {}
    for line in (run / "dotnet-runtimes.log").read_text().splitlines():
        match = re.fullmatch(r"(\S+) (\S+) \[(.+)\]", line)
        if match and match[1] in SHARED_FRAMEWORKS and match[2] == SHARED_VERSION:
            require(match[1] not in candidates, f"存在多个 {match[1]} {SHARED_VERSION} 运行时。")
            candidates[match[1]] = Path(match[3]) / SHARED_VERSION
    require(set(candidates) == set(SHARED_FRAMEWORKS), "缺少用于依赖对账的 .NET 共享框架运行时。")
    shared_assets = {}
    for framework, folder in candidates.items():
        manifest = folder / f"{framework}.deps.json"
        deps = read_json(manifest)
        shutil.copyfile(manifest, run / manifest.name)
        for node in deps["targets"][deps["runtimeTarget"]["name"]].values():
            for asset in selected_runtime_assets(node):
                if (folder / asset).is_file():
                    shared_assets.setdefault(asset, []).append(f"{framework}/{SHARED_VERSION}")
    return shared_assets


def inspect_entry(run, entry, graph, built, packages, batch_packages, paths, shared_assets):
    deps = read_json(built / f"{entry}.deps.json")
    target = deps["targets"][deps["runtimeTarget"]["name"]]
    reconciled = verify_runtime_dependencies(entry, graph, deps, shared_assets)
    write_json(run / "graphs" / entry / "runtime-dependency-reconciliation.json", reconciled)
    found = {node.split("/")[0]: node.split("/")[1] for node, row in deps["libraries"].items()
             if row["type"] == "package"}

    expected = FRAMEWORK | PROVIDER
    require(all(packages[name]["version"] == version == found.get(name) for name, version in expected.items()),
            f"{entry} 的框架及 Provider 版本不符。")
    framework_packages = {name for name in packages if name.lower().startswith(("abp", "du.", "automapper"))}
    require(framework_packages == set(FRAMEWORK), f"{entry} 混入额外框架或映射包：{framework_packages}。")
    rows = {}
    for name, version in expected.items():
        package = packages[name]
        if name in FRAMEWORK:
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


def verify_graphs(run, work, artifacts, entries, dotnet, capture, batch_packages):
    shared_assets = read_shared_runtime_assets(run)
    write_json(run / "shared-runtime-assets.json", shared_assets)
    graphs = run / "graphs"
    inventory = {}
    paths = set()
    required_direct = {
        "MultipleDbContextEfCoreDemo.Core": {name: "[10.5.4]" for name in CORE_REFS},
        "MultipleDbContextEfCoreDemo.Migrator": {LOGGING_REF: "[10.5.4]"},
        "MultipleDbContextEfCoreDemo.EntityFrameworkCore": {"Microsoft.EntityFrameworkCore.SqlServer": "[10.0.15]"}
    }
    direct = {}
    for folder in sorted((artifacts / "obj").iterdir()):
        assets = folder / "project.assets.json"
        if not assets.exists():
            continue
        graph = read_json(assets)
        dest = graphs / folder.name
        dest.mkdir(parents=True)
        shutil.copyfile(assets, dest / assets.name)
        built = artifacts / "bin" / folder.name / "release"
        for suffix in (".deps.json", ".runtimeconfig.json"):
            output = built / (folder.name + suffix)
            if output.exists():
                shutil.copyfile(output, dest / output.name)
        packages = package_inventory(graph, work, batch_packages)
        write_json(dest / "package-inventory.json", packages)
        if folder.name in required_direct:
            deps = graph["project"]["frameworks"]["net10.0"]["dependencies"]
            observed = {name: normalized_range(row["version"]) for name, row in deps.items()
                        if name.startswith(("Abp", "Du.")) or name in required_direct[folder.name]}
            require(observed == required_direct[folder.name], f"{folder.name} 的直接引用不符：{observed}。")
            direct[folder.name] = observed
        if folder.name in entries:
            inventory[folder.name] = inspect_entry(run, folder.name, graph, built, packages, batch_packages,
                                                   paths, shared_assets)

    require(set(inventory) == set(entries), "未取得两个入口的依赖对账。")
    require(direct.keys() == required_direct.keys(), "未取得完整的直接引用。")
    write_json(run / "direct-references.json", direct)
    for entry in entries:
        dest = graphs / entry
        deps = read_json(dest / f"{entry}.deps.json")
        design_packages = [name for name in ("Design", "Tools", "Analyzers")
                           if f"Microsoft.EntityFrameworkCore.{name}/10.0.15" not in deps["libraries"]]
        require(design_packages == ["Design", "Tools", "Analyzers"], f"{entry} 混入 EF 设计或分析工具。")
    probe_output = artifacts / "bin" / "Probe" / "release"
    files = "\n".join(sorted(paths)) + "\n"
    (run / "static-assembly-inputs.txt").write_text(files)
    _, output = capture("inspect-assets", [dotnet, "Probe.dll", "inspect-assets"], cwd=probe_output,
                        data=files, input_label="static-assembly-inputs.txt")
    metadata = {row["path"]: row for row in map(json.loads, output.splitlines())}
    require(metadata.keys() == paths, "静态 DLL 清单不完整。")
    for entry, rows in inventory.items():
        sources = {}
        for name, row in rows.items():
            for asset in row["selectedAssets"].values():
                identity = metadata[asset["packagePath"]]
                simple = identity["fullName"].split(",")[0]
                require(simple == name.removeprefix("Du.") and identity["sha256"] == asset["sha256"],
                        f"{name} 的静态程序集名称或摘要不同。")
                require(sources.setdefault(simple, name) == name, f"{entry} 中 {simple} 有多个来源。")
                asset["assembly"] = identity
                if asset["kind"] != "compile":
                    require(asset["depsMetadata"]["assemblyVersion"] == identity["version"]
                            and asset["depsMetadata"]["fileVersion"] == identity["fileVersion"],
                            f"{entry} 中 {name} 的 .deps.json 和包内 DLL 身份不同。")
        write_json(graphs / entry / "asset-reconciliation.json", rows)
    return inventory


def verify_loaded(run, label, inventory):
    log = read_json(run / f"{label}-assemblies.json")
    host = (run / f"{label}-host.log").read_text()
    for framework in SHARED_FRAMEWORKS:
        pattern = rf"Chose FX version \[.*[/\\]{re.escape(framework)}[/\\]{re.escape(SHARED_VERSION)}\]"
        require(re.search(pattern, host), f"{label} 未选择 {framework} {SHARED_VERSION}。")
    require(log["FrameworkDescription"] == f".NET {SHARED_VERSION}", f"{label} 的实际运行版本不同。")
    loaded = {}
    for row in log["assemblies"]:
        simple = row["FullName"].split(",")[0]
        require(simple not in loaded, f"{label} 多次加载 {simple}。")
        loaded[simple] = row
    required = REQUIRED_AT_RUNTIME | ({"Abp.Castle.Log4Net"} if label.startswith("migrator") else {"Abp.AutoMapper", "AutoMapper"})
    require(required <= loaded.keys(), f"{label} 缺少预期加载：{required - loaded.keys()}。")
    report = {}
    for package, proof in inventory.items():
        simple = package.removeprefix("Du.")
        if simple not in loaded:
            report[package] = {"state": "not-loaded"}
            continue
        row = loaded.pop(simple)
        candidates = [asset for asset in proof["selectedAssets"].values()
                      if asset.get("outputPath") == row["Location"]]
        require(len(candidates) == 1 and row["defaultLoadContext"],
                f"{label} 的 {simple} 缺少唯一运行时包资产或默认加载上下文。")
        selected = candidates[0]
        disk = row["disk"]
        require(row["FullName"] == disk["fullName"] == selected["assembly"]["fullName"]
                and disk["sha256"] == selected["sha256"],
                f"{label} 的 {simple} 加载身份或摘要不同。")
        folder = selected["archiveMember"].split("/")[-2]
        require(row["targetFramework"] == folder.replace("net", ".NETCoreApp,Version=v"),
                f"{label} 的 {simple} 实际程序集目标与包目录不符。")
        report[package] = {"state": "loaded", "asset": selected["archiveMember"], "loaded": row}
    require(not loaded, f"{label} 加载未登记的框架或 Provider 程序集：{list(loaded)}。")
    write_json(run / f"{label}-loaded-reconciliation.json", report)

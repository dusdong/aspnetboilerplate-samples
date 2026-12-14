"""双库样例的公开输入、原冻结批、Probe 和实际加载核验。"""

import json
from pathlib import Path
import re
import shutil
import sys
from xml.etree import ElementTree as ET

samples_root = str(Path(__file__).resolve().parents[3])
if samples_root not in sys.path:
    sys.path.insert(0, samples_root)
from samples_validation.packages import (
    CORE_REFS, EF_VERSION, FRAMEWORK, LOGGING_REF, PROVIDER, PUBLIC_MANIFEST_SHA,
    SHARED_FRAMEWORKS, SHARED_VERSION, SOURCE, digest, inspect_entry, normalized_range,
    package_inventory, read_json, read_public_manifest, read_shared_runtime_assets, require, write_json,
)

BATCH_SHA = "6b9f93d3d7495f7c3783740034c2fa6c33734099f4024781c57f3b20875138a6"
PUBLIC_EVIDENCE_REF = "cfb78d3f6dda8b209ad1f86193cfabb06c227a0f"
PUBLIC_MANIFEST = "verified-downloads.json"
PUBLIC_EVIDENCE = "package-evidence.json"
PUBLIC_EVIDENCE_SHA = "c681ada0785365c4efd445bfccb71e06316771241f0ceb508c2e6d6648683e68"
REQUIRED_AT_RUNTIME = {"Abp", "Abp.EntityFrameworkCore", "Abp.ZeroCore", "Abp.ZeroCore.EntityFrameworkCore", *PROVIDER}


def public_evidence_url(filename):
    return (f"https://raw.githubusercontent.com/dusdong/du.aspnetboilerplate/{PUBLIC_EVIDENCE_REF}"
            f"/docs/maintenance/r5-webhook-public-evidence/{filename}")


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


def verify_graphs(run, work, artifacts, entries, dotnet, capture, batch_packages):
    shared_assets = read_shared_runtime_assets(run)
    write_json(run / "shared-runtime-assets.json", shared_assets)
    graphs = run / "graphs"
    inventory = {}
    paths = set()
    required_direct = {
        "MultipleDbContextEfCoreDemo.Core": {name: "[10.5.4]" for name in CORE_REFS},
        "MultipleDbContextEfCoreDemo.Migrator": {LOGGING_REF: "[10.5.4]"},
        "MultipleDbContextEfCoreDemo.EntityFrameworkCore": {
            f"Microsoft.EntityFrameworkCore.{name}": f"[{EF_VERSION}]" for name in ("SqlServer", "Design", "Tools")
        }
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
        design_packages = {"Microsoft.EntityFrameworkCore." + name for name in ("Design", "Tools", "Analyzers")}
        require(not any(key.split("/")[0] in design_packages for key in deps["libraries"]),
                f"{entry} 混入 EF 设计或分析工具。")
    probe_output = artifacts / "bin" / "Probe" / "release"
    return inspect_assemblies(graphs, run, paths, inventory, capture, dotnet, probe_output)


def inspect_assemblies(graphs, run, paths, inventory, capture, dotnet, probe_output):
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


def verify_loaded(run, label, inventory, *, shared_version=SHARED_VERSION):
    log = read_json(run / f"{label}-assemblies.json")
    host = (run / f"{label}-host.log").read_text()
    for framework in SHARED_FRAMEWORKS:
        pattern = rf"Chose FX version \[.*[/\\]{re.escape(framework)}[/\\]{re.escape(shared_version)}\]"
        require(re.search(pattern, host), f"{label} 未选择 {framework} {shared_version}。")
    require(log["FrameworkDescription"] == f".NET {shared_version}", f"{label} 的实际运行版本不同。")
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

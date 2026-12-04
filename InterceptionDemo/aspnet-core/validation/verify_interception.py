"""核对拦截探针选中的包成员、Release 文件及实际加载记录。"""

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def verify_identity(side, directory, cache, package_proofs):
    tfm = "net8.0" if side == "original" else "net10.0"
    graph = json.loads((directory / "InterceptionProbe.project.assets.json").read_bytes())
    require(set(graph["targets"]) == {tfm} and set(graph["packageFolders"]) == {str(cache)},
            "还原目标框架或包缓存与预期不同。")
    nuget = "https://api.nuget.org/v3/index.json"
    allowed_sources = {nuget, *(row["source"] for row in package_proofs.values())}
    require(set(graph["project"]["restore"]["sources"]) == allowed_sources,
            "还原源与本次输入不同。")
    names = {key.split("/")[0] for key in graph["libraries"] if key.startswith("Du.")}
    require(names == set(package_proofs), f"Du 包集合与预期不同：{sorted(names)}")
    if side == "original":
        require("Abp/9.0.0" in graph["libraries"], "原版未解析到 Abp/9.0.0。")

    loaded = {}
    passed = []
    summary = []
    for line in (directory / "probe.log").read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields[0] == "assembly":
            _, identity, location, hash_value, framework = fields
            path = Path(location)
            require(path == directory / "release" / path.name and path.name not in loaded
                    and digest(path) == hash_value, f"实载路径、次数或 SHA-256 不符：{identity}")
            loaded[path.name] = {"identity": identity, "path": location, "sha256": hash_value, "tfm": framework}
        elif fields[0] == "case":
            require(fields[2:] == ["PASS"], f"场景未通过：{line}")
            passed.append(fields[1])
        elif fields[0] == "summary":
            summary.append(fields[1:])
    count = len(passed)
    require(count > 0 and len(set(passed)) == count and
            summary == [[f"passed={count}", "failed=0", f"executed={count}"]], "探针逐例结果与汇总不同。")
    required_loaded = {"Abp.dll", "Abp.AutoMapper.dll", "Abp.ZeroCore.dll", "AutoMapper.dll",
                       "Castle.Core.dll", "Castle.Windsor.dll", "InterceptionProbe.dll"}
    require(required_loaded <= loaded.keys(), f"缺少实载程序集：{sorted(required_loaded - loaded.keys())}")

    selected = {}
    package_dlls = set()
    for identity, node in graph["targets"][tfm].items():
        if node["type"] != "package":
            continue
        name, version = identity.split("/")
        folder = cache / graph["libraries"][identity]["path"]
        proof = package_proofs.get(name)
        source = json.loads((folder / ".nupkg.metadata").read_bytes())["source"]
        require(source == (proof["source"] if proof else nuget), f"{identity} 的包来源不符。")
        if not (proof or name.startswith(("Abp", "AutoMapper", "Castle."))):
            continue
        nupkg = folder / f"{name.lower()}.{version.lower()}.nupkg"
        archive_hash = digest(nupkg)
        if proof:
            require(archive_hash == proof["sha256"], f"{identity} 归档与冻结或签后材料不同。")
        members = {}
        with ZipFile(nupkg) as archive:
            for asset in sorted(set(node.get("compile", {})) | set(node.get("runtime", {}))):
                if not asset.endswith(".dll"):
                    continue
                asset_hash = sha256(archive.read(asset)).hexdigest()
                require(digest(folder / asset) == asset_hash, f"{identity} 解包资产不同：{asset}")
                if proof and "signedMembers" in proof:
                    require(proof["signedMembers"].get(asset) == asset_hash, f"{asset} 与签后材料不同。")
                if asset in node.get("runtime", {}):
                    dll = Path(asset).name
                    package_dlls.add(dll)
                    require(digest(directory / "release" / dll) == asset_hash, f"Release {dll} 与归档资产不同。")
                members[asset] = asset_hash
        selected[identity] = {"source": source, "archiveSha256": archive_hash, "members": members}
    external_dlls = {dll for dll in loaded if dll.startswith(("Abp", "Castle.", "AutoMapper"))}
    require(external_dlls <= package_dlls, f"实载 DLL 缺少对应包资产：{sorted(external_dlls - package_dlls)}")
    write_json(directory / "identity.json", {"tfm": tfm, "cases": passed, "assemblies": loaded,
                                             "packages": selected})

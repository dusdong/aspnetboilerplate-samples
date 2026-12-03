"""使用签后公开包或冻结候选运行 R5 双库样例，保存脱敏验收回执。"""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import time

from verify_packages import (BATCH_SHA, PUBLIC_EVIDENCE, PUBLIC_EVIDENCE_REF, PUBLIC_EVIDENCE_SHA,
                             PUBLIC_EVIDENCE_URL, PUBLIC_MANIFEST, PUBLIC_MANIFEST_SHA, prepare_batch,
                             prepare_public, read_public_manifest, verify_graphs, verify_loaded)

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent
MIGRATOR = "MultipleDbContextEfCoreDemo.Migrator"
PROBE = "Probe"
SDK = "10.0.404"
IMAGE = ("mcr.microsoft.com/mssql/server@sha256:"
         "0ec7739e1c5ec2f57861facbe1f2b74f1d3e147c7c97edf91eeea920c5944d9c")


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def capture_inputs(run, capture):
    capture("samples-head", ["git", "-C", str(SAMPLE), "rev-parse", "HEAD"])
    capture("samples-diff", ["git", "-C", str(SAMPLE), "diff", "--binary", "HEAD", "--", "."])
    for name in ("Probe/Probe.csproj", "Probe/Program.cs", "Probe/StartupHook.cs", "Probe/TenantRoleProbe.cs", "snapshot.sql",
                 "verify-r5.py", "verify_packages.py", "../../README.md",
                 "../src/MultipleDbContextEfCoreDemo.Core/MultipleDbContextEfCoreDemo.Core.csproj",
                 "../src/MultipleDbContextEfCoreDemo.Migrator/MultipleDbContextEfCoreDemo.Migrator.csproj",
                 "../src/MultipleDbContextEfCoreDemo.EntityFrameworkCore/MultipleDbContextEfCoreDemo.EntityFrameworkCore.csproj",
                 "../src/MultipleDbContextEfCoreDemo.EntityFrameworkCore/EntityFrameworkCore/SampleConnectionStringResolver.cs"):
        path = (HERE / name).resolve()
        dest = run / "candidate-files" / path.relative_to(SAMPLE.parent)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    inputs = {str(path.relative_to(run / "candidate-files")): sha256(path.read_bytes()).hexdigest()
              for path in (run / "candidate-files").rglob("*") if path.is_file()}
    (run / "candidate-files-sha256.json").write_text(json.dumps(inputs, indent=2) + "\n")


def verify_database(lines, migrations, kind, inserted):
    database_rows = [line.split("|")[1:] for line in lines if line.startswith("MIGRATION|")]
    check(database_rows == [[item, "10.0.15"] for item in migrations],
          f"{kind} 的迁移 ID 或版本与预期不符。")
    table, other = ("PERSONS", "COURSES") if kind == "Default" else ("COURSES", "PERSONS")
    own, marker = table[:-1], inserted[1] if inserted else None
    check(f"TABLE|dbo.{table.title()}" in lines and f"TABLE|dbo.{other.title()}" not in lines,
          f"{kind} 的业务表归属不符。")
    check(sum(line.startswith(f"{other}_ABSENT|208|") for line in lines) == 1,
          f"{kind} 的反向业务表查询没有返回 SQL 208。")
    check([line for line in lines if line.startswith(own + "|")] ==
          ([f"{own}|{inserted[0]}|{marker}"] if inserted else []), f"{kind} 的业务行不符。")
    check(f"{table}_COUNT|{int(inserted is not None)}" in lines, f"{kind} 的业务行数不符。")
    if kind == "Second":
        tables = [row for row in lines if row.startswith("TABLE|")]
        check(len(tables) == 2 and set(tables) == {"TABLE|dbo.Courses", "TABLE|dbo.__EFMigrationsHistory"},
              "Second 只应包含 Courses 和迁移历史。")
        return
    expected_seed = {
        "TENANT|": ["1|Default|Default|1|1|0|shared"],
        "EDITION|": ["1|Standard|Standard"],
        "USER|": ["1|HOST|admin|1|0", "2|1|admin|1|0"],
        "ROLE|": ["1|HOST|Admin|1|1|0", "2|1|Admin|0|1|0"],
        "USER_ROLE|": ["1|HOST|1|admin|1|Admin", "2|1|2|admin|2|Admin"],
        "PERMISSION_COUNT|": ["HOST|4", "1|3"],
    }
    for prefix, values in expected_seed.items():
        observed = [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]
        check(observed == values, f"Default 的 {prefix} 种子身份、归属或计数不同。")


    permission_rows = [line.removeprefix("PERMISSION|").rsplit("|", 1)
                       for line in lines if line.startswith("PERMISSION|")]
    common_permissions = ("Pages.Roles", "Pages.Users", "Pages.Users.Activation")
    expected_permissions = [
        f"{tenant}|RolePermissionSetting|{role}|NONE|{name}|1"
        for tenant, role, names in (("HOST", 1, ("Pages.Roles", "Pages.Tenants", *common_permissions[1:])),
                                    ("1", 2, common_permissions))
        for name in names
    ]
    check([value for value, _ in permission_rows] == expected_permissions,
          "Default 的权限键、角色或用户归属、授权状态不同。")
    permission_ids = [int(id_) for _, id_ in permission_rows]
    check(all(id_ > 0 for id_ in permission_ids) and len(set(permission_ids)) == len(permission_ids),
          "Default 的种子权限记录 ID 无效。")


def verify_scenarios(probe_output, snapshots, databases, marker):
    stages = ("write", "read", "rollback-observed", "rollback-exception")
    events = {"Person": [], "Course": []}
    for line in probe_output.splitlines():
        if not line.startswith("{"):
            continue
        row = json.loads(line)
        stage = row["observation"]
        check(stage != "probe-failure", "Probe 回执含非预期异常。")
        if stage in stages:
            data = row["data"]
            entity = data.get("entity")
            check(entity in events, f"{stage} 回执的实体不符。")
            events[entity].append((stage, data))

    business = {}
    scenarios = []
    for kind, entity, table in (("Default", "Person", "dbo.Persons"), ("Second", "Course", "dbo.Courses")):
        database = databases[kind]
        label = f"{kind}/{entity}"
        entity_events = events[entity]
        for stage in stages:
            count = sum(observed_stage == stage for observed_stage, _ in entity_events)
            check(count == 1, f"{label} 的 {stage} 观察应恰有一条，实际 {count} 条。")
        check(tuple(stage for stage, _ in entity_events) == stages, f"{label} 的观察顺序不符。")

        write, read, rollback, error = (data for _, data in entity_events)
        committed_marker = f"{marker}-{entity.lower()}"
        rollback_marker = committed_marker + "-rollback"
        committed_id = write.get("id")
        rollback_id = rollback.get("id")
        check(write.get("completed") is True and type(committed_id) is int and committed_id > 0,
              f"{label} 的提交回执不符。")
        check((read.get("id"), read.get("marker"), read.get("count")) == (committed_id, committed_marker, 1),
              f"{label} 的新工作单元读回回执不符。")
        observed_route = (rollback.get("database"), rollback.get("table"))
        check(observed_route == (database, table),
              f"{label} 的 rollback-observed 应查询 {database}/{table}，实际 {observed_route!r}。")
        check(type(rollback_id) is int and rollback_id > 0 and rollback_id != committed_id and
              rollback.get("marker") == rollback_marker and rollback.get("transaction") is True and
              rollback.get("count") == 1, f"{label} 的 rollback-observed ID、标记、事务或行数不符。")
        check((error.get("id"), error.get("marker"), error.get("exception")) ==
              (rollback_id, rollback_marker, "ExpectedRollbackException"), f"{label} 的预期异常回执不符。")

        lines = snapshots[kind]
        check([line for line in lines if line.startswith("DATABASE|")] == [f"DATABASE|{database}"] and
              lines.count(f"TABLE|{table}") == 1, f"{label} 的独立 SQL 库名或表不符。")
        rows = [line.split("|", 2)[1:] for line in lines if line.startswith(f"{entity.upper()}|")]
        committed = [row for row in rows if row[1] == committed_marker]
        rolled_back = [row for row in rows if row[1] == rollback_marker]
        check(committed == [[str(committed_id), committed_marker]], f"{label} 的提交记录独立终读不符。")
        check(not rolled_back, f"{label} 的回滚标记独立终读应为零行，实际 {len(rolled_back)} 行。")

        business[kind] = (committed_id, committed_marker)
        scenarios.extend([
            {"kind": kind, "entity": entity, "database": database, "table": table, "scenario": "commit",
             "id": committed_id, "marker": committed_marker, "independentCount": len(committed)},
            {"kind": kind, "entity": entity, "database": database, "table": table, "scenario": "rollback",
             "id": rollback_id, "marker": rollback_marker, "transactionCount": rollback["count"],
             "exception": error["exception"], "independentCount": len(rolled_back),
             "committedId": committed_id, "committedCount": len(committed)},
        ])
    return business, scenarios


def verify_tenant_roles(output, snapshots, database, marker):
    events = {}
    for line in output.splitlines():
        if line.startswith("{"):
            event = json.loads(line)
            events.setdefault(event["observation"], []).append(event["data"])
    check(events.get("db07-complete") == [{"database": database, "marker": marker, "scenarios": 4}],
          "DB-07 缺少完整通过回执。")
    tenants = events.get("db07-tenant-created", [])
    check(len(tenants) == 1, "DB-07 缺少唯一的租户 B 创建回执。")
    tenant = tenants[0]
    check(sum(line.startswith(f'TENANT|{tenant["tenantId"]}|{tenant["TenancyName"]}|')
              and line.endswith("|1|0|shared") for line in snapshots["Default"]) == 1,
          "最终独立 SQL 缺少活动的共享租户 B。")
    sql = events.get("db07-sql", [])
    check([row["phase"] for row in sql] == ["created", "own-updated", "after-a-to-b", "after-b-to-a"],
          "DB-07 角色 SQL 缺少必需阶段。")
    denied = events.get("db07-target-invisible", [])
    check([row["Side"] for row in denied] == ["a", "b"], "DB-07 缺少双向目标不可见回执。")
    return {"database": database, "marker": marker, "tenantB": tenant, "sessions": events["db07-session"],
            "created": events["db07-created"], "visible": events["db07-visible"],
            "ownUpdates": events["db07-own-updated"], "invisibleTargets": denied, "roleSql": sql}


def run_databases(run, env, capture, artifacts, dotnet, inventory, suffix, tenant_roles):
    name = "r5-dbcontext-target-" + suffix.lower().replace("_", "-")
    databases = {kind: f"R5DbTarget_{kind}_{suffix}" for kind in ("Default", "Second")}
    marker = "db07-" + suffix.replace("_", "") if tenant_roles else "r5-target-" + suffix
    password = "R5!" + secrets.token_urlsafe(32)
    env["MSSQL_SA_PASSWORD"] = password
    env["DBCONTEXT_SAMPLE_MARKER"] = marker
    (run / "inputs.json").write_text(json.dumps(
        {"databases": databases, "marker": marker, "container": name, "image": IMAGE}, indent=2) + "\n")
    sqlcmd = ["docker", "exec", "-i", name, "sh", "-c",
              'SQLCMDPASSWORD="$MSSQL_SA_PASSWORD" exec /opt/mssql-tools18/bin/sqlcmd '
              '-S localhost -U sa -C -b -h -1 -W -l 3 -d "$1"', "_"]
    snapshot_sql = (HERE / "snapshot.sql").read_text()
    (run / "snapshot.sql").write_text(snapshot_sql)

    def snapshot(stage):
        snapshots = {}
        for kind, database in databases.items():
            _, output = capture(f"{stage}-{kind}", [*sqlcmd, database], data=snapshot_sql,
                                input_label="snapshot.sql")
            lines = output.splitlines()
            check(f"DATABASE|{database}" in lines, f"{stage}/{kind} 的独立 SQL 查询未命中 {database}。")
            snapshots[kind] = lines
        return snapshots

    def run_entry(label, entry, *args):
        output = artifacts / "bin" / entry / "release"
        observer = artifacts / "bin" / PROBE / "release" / f"{PROBE}.dll"
        local_env = {
            "DOTNET_STARTUP_HOOKS": str(observer),
            "DBCONTEXT_SAMPLE_ASSEMBLIES": str(run / f"{label}-assemblies.json"),
            "DOTNET_HOST_TRACE": "1",
            "DOTNET_HOST_TRACEFILE": str(run / f"{label}-host.log"),
        }
        return capture(label, [dotnet, f"{entry}.dll", *args], cwd=output, extra_env=local_env, expected=None)

    migrations = SAMPLE / "src/MultipleDbContextEfCoreDemo.EntityFrameworkCore/Migrations"
    migration_ids = {}
    for kind, folder, count in (("Default", migrations, 29),
                                ("Second", migrations / "MultipleDbContextEfCoreDemoSecondDb", 1)):
        ids = [re.search(r'\[Migration\("([^"]+)"\)\]', path.read_text()).group(1)
               for path in sorted(folder.glob("*.Designer.cs"))]
        check(len(set(ids)) == len(ids) == count, f"{kind} 源码迁移数不符。")
        migration_ids[kind] = ids
        (run / f"expected-{kind}-migrations.txt").write_text("\n".join(ids) + "\n")

    container_id = None
    try:
        _, container_id = capture("container-run", ["docker", "run", "--detach", "--pull=never",
            "--platform", "linux/amd64", "--name", name, "--publish", "127.0.0.1::1433",
            "--env", "ACCEPT_EULA=Y", "--env", "MSSQL_SA_PASSWORD", IMAGE])
        container_id = container_id.strip()
        for attempt in range(1, 31):
            code, _ = capture(f"ready-{attempt:02d}", [*sqlcmd, "master"], expected=None,
                              data="SET NOCOUNT ON; SELECT 1;\n", input_label="SELECT 1")
            if code == 0:
                break
            time.sleep(2)
        else:
            raise RuntimeError("专用 SQL Server 未就绪。")
        _, binding = capture("container-port", ["docker", "port", name, "1433/tcp"])
        capture("sql-server-version", [*sqlcmd, "master"],
                data="SET NOCOUNT ON; SELECT @@VERSION;\n", input_label="SELECT @@VERSION")
        host, port = binding.strip().split(":")
        check(host == "127.0.0.1" and port.isdigit(), "SQL Server 未绑定预期的环回端口。")
        for kind, database in databases.items():
            env[f"ConnectionStrings__{kind}"] = (
                f"Server={host},{port};Database={database};User Id=sa;Password={password};"
                "Encrypt=True;TrustServerCertificate=True;")
        create = "".join(f"CREATE DATABASE [{database}];\nGO\n" for database in databases.values())
        (run / "create.sql").write_text(create)
        capture("create-databases", [*sqlcmd, "master"], data=create, input_label="create.sql")
        for kind, rows in snapshot("empty").items():
            check("TABLE_COUNT|0" in rows and
                  all(any(line.startswith(f"{table}_ABSENT|208|") for line in rows)
                      for table in ("PERSONS", "COURSES")), f"{kind} 启动前存在业务对象。")

        code, _ = run_entry("migrator-first", MIGRATOR, "-q")
        first = snapshot("first")
        check(code == 0, "Migrator 首跑失败。")
        verify_loaded(run, "migrator-first", inventory[MIGRATOR])
        for kind, rows in first.items():
            verify_database(rows, migration_ids[kind], kind, None)

        if tenant_roles:
            code, output = run_entry("probe", PROBE, "tenant-roles")
            final = snapshot("tenant-roles-final")
            check(code == 0, "DB-07 定向入口失败。")
            verify_loaded(run, "probe", inventory[PROBE])
            check(final["Second"] == first["Second"], "DB-07 第二库快照在角色操作后发生变化。")
            report = verify_tenant_roles(output, final, databases["Default"], marker)
            report["migrationCounts"] = {kind: len(ids) for kind, ids in migration_ids.items()}
            (run / "assertions.json").write_text(json.dumps(report, indent=2) + "\n")
            return

        code, output = run_entry("probe", PROBE)
        before = snapshot("before-rerun")
        check(code == 0, "定向入口失败。")
        verify_loaded(run, "probe", inventory[PROBE])
        business, scenarios = verify_scenarios(output, before, databases, marker)
        for kind, rows in before.items():
            verify_database(rows, migration_ids[kind], kind, business[kind])
            business_prefixes = ("PERSONS_COUNT|", "PERSON|", "COURSES_COUNT|", "COURSE|")
            check([line for line in rows if not line.startswith(business_prefixes)] ==
                  [line for line in first[kind] if not line.startswith(business_prefixes)],
                  f"{kind} 除业务行外出现其他变化。")

        code, _ = run_entry("migrator-rerun", MIGRATOR, "-q")
        after = snapshot("after-rerun")
        check(code == 0, "Migrator 重跑失败。")
        verify_loaded(run, "migrator-rerun", inventory[MIGRATOR])
        check(before == after, "同一对库的重跑前后 SQL 快照不同。")
        for kind, rows in after.items():
            verify_database(rows, migration_ids[kind], kind, business[kind])
        (run / "assertions.json").write_text(json.dumps({
            "migrationCounts": {kind: len(ids) for kind, ids in migration_ids.items()},
            "businessRows": business, "scenarios": scenarios, "sameSqlSnapshotsBeforeAndAfterRerun": True
        }, indent=2) + "\n")
    finally:
        if container_id:
            capture("container-remove", ["docker", "rm", "--force", container_id])
        _, residual = capture("container-status-after-cleanup", ["docker", "ps", "-a",
            "--filter", f"name=^{name}$", "--format", "{{.Names}}"])
        check(not residual.strip(), "本轮专用 SQL Server 容器仍存在。")


def prepare_packages(run, config, capture, batch, manifest):
    if batch is not None:
        batch = batch.resolve()
        packages = prepare_batch(batch, config)
        shutil.copyfile(batch / "manifest.json", run / "frozen-manifest.json")
        (run / "frozen-manifest.sha256").write_text(BATCH_SHA + "\n")
        return packages

    def download(filename):
        capture(f"download-{filename}", ["curl", "--fail", "--silent", "--show-error", "--location",
                "--connect-timeout", "12", "--max-time", "30", "--retry", "2",
                "--header", "Accept: application/vnd.github.raw+json", "--write-out",
                "%{http_code} %{url_effective}\n", "-o", str(run / filename),
                f"{PUBLIC_EVIDENCE_URL}{filename}?ref={PUBLIC_EVIDENCE_REF}"])

    local_manifest = run / PUBLIC_MANIFEST
    if manifest is None:
        download(PUBLIC_MANIFEST)
    else:
        shutil.copyfile(manifest, local_manifest)
    manifest_data = read_public_manifest(local_manifest)
    download(PUBLIC_EVIDENCE)
    packages = prepare_public(manifest_data, run / PUBLIC_EVIDENCE, config)
    (run / "public-inputs.sha256").write_text(
        f"{PUBLIC_MANIFEST_SHA}  {PUBLIC_MANIFEST}\n{PUBLIC_EVIDENCE_SHA}  {PUBLIC_EVIDENCE}\n")
    return packages


def validate(run, work, dotnet, batch, manifest, tenant_roles):
    env = dict(os.environ)
    for name in ("DOTNET_STARTUP_HOOKS", "DOTNET_HOST_TRACE", "DOTNET_HOST_TRACEFILE"):
        env.pop(name, None)
    env.update(NUGET_PACKAGES=str(work / "packages"), NUGET_HTTP_CACHE_PATH=str(work / "http"),
               NUGET_SCRATCH=str(work / "scratch"), DOTNET_CLI_HOME=str(work / "dotnet"),
               NUGET_PLUGINS_CACHE_PATH=str(work / "plugins"), DOTNET_CLI_TELEMETRY_OPTOUT="1")
    config = work / "NuGet.Config"
    global_json = work / "global.json"
    global_json.write_text(json.dumps({"sdk": {"version": SDK, "rollForward": "disable"}}) + "\n")

    def capture(label, cmd, *, cwd=work, data=None, input_label=None, extra_env=None, expected=0):
        with (run / "commands.log").open("a") as log:
            detail = shlex.join(cmd)
            if extra_env:
                detail = shlex.join([f"{key}={value}" for key, value in extra_env.items()]) + " " + detail
            log.write(f"{label}\t{cwd}\t{detail}" + (f" < {input_label}" if input_label else "") + "\n")
        result = subprocess.run(cmd, cwd=cwd, env=env | (extra_env or {}), input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
        output = result.stdout
        for key in ("ConnectionStrings__Default", "ConnectionStrings__Second", "MSSQL_SA_PASSWORD"):
            if env.get(key):
                output = output.replace(env[key], "[redacted]")
        (run / f"{label}.log").write_text(output)
        with (run / "exits.tsv").open("a") as exits:
            exits.write(f"{label}\t{result.returncode}\n")
        check(expected is None or result.returncode == expected, f"{label} 退出 {result.returncode}。")
        return result.returncode, output

    package_inputs = prepare_packages(run, config, capture, batch, manifest)
    for item in (config, global_json):
        shutil.copyfile(item, run / item.name)
    capture_inputs(run, capture)
    capture("dotnet-info", [dotnet, "--info"])
    capture("dotnet-runtimes", [dotnet, "--list-runtimes"])
    caches = {key: {"path": env[key], "empty": not any(Path(env[key]).glob("*"))}
              for key in ("NUGET_PACKAGES", "NUGET_HTTP_CACHE_PATH", "NUGET_PLUGINS_CACHE_PATH")}
    check(all(row["empty"] for row in caches.values()), "还原缓存起点应为空。")
    (run / "cold-caches.json").write_text(json.dumps(caches, indent=2) + "\n")
    artifacts = work / "artifacts"
    args = [str(HERE / PROBE / f"{PROBE}.csproj"), "--artifacts-path", str(artifacts),
            "--disable-build-servers", "-p:R5Sample=true", "-p:Configuration=Release"]
    capture("restore", [dotnet, "restore", *args, "--configfile", str(config), "--no-http-cache", "--force",
                        "-p:RestoreAdditionalProjectSources=", "-p:RestoreFallbackFolders=",
                        "-p:RestoreAdditionalProjectFallbackFolders=", "-p:DisableImplicitNuGetFallbackFolder=true"])
    capture("build", [dotnet, "build", *args, "--no-restore"])
    inventory = verify_graphs(run, work, artifacts, (MIGRATOR, PROBE), dotnet, capture, package_inputs)
    run_databases(run, env, capture, artifacts, dotnet, inventory, run.name.removeprefix("run-"), tenant_roles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--batch", type=Path, help="使用包含 manifest.json、candidates 和 carry 的本地冻结目录")
    inputs.add_argument("--manifest", type=Path, help="使用已下载的公开签后清单，仍校验其固定 SHA-256")
    parser.add_argument("--mode", choices=("db05", "db07"), default="db05",
                        help="db05 验证双库仓储，db07 验证共享 Default 的角色租户隔离")
    parser.add_argument("--dotnet", default="dotnet")
    args = parser.parse_args()
    if args.mode == "db07" and args.batch is not None:
        parser.error("DB-07 使用公开包。")
    dotnet = shutil.which(args.dotnet)
    check(dotnet is not None, "未找到 dotnet。")
    dotnet = str(Path(dotnet).resolve())
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + secrets.token_hex(3)
    run = args.output.resolve() / ("run-" + suffix)
    run.mkdir(parents=True)
    print(run, flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix="r5-dbcontext-target.") as temp:
            work = Path(temp).resolve()
            (run / "workpath").write_text(str(work) + "\n")
            validate(run, work, dotnet, args.batch, args.manifest, args.mode == "db07")
    except Exception as error:
        (run / "outcome.txt").write_text(f"failed: {error}\n")
        raise
    else:
        (run / "outcome.txt").write_text("passed\n")


if __name__ == "__main__":
    main()

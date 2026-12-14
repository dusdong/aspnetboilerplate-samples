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
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent
sys.path.insert(0, str(SAMPLE.parents[1]))

from verify_packages import (BATCH_SHA, EF_VERSION, PUBLIC_EVIDENCE, PUBLIC_EVIDENCE_SHA,
                             PUBLIC_MANIFEST, PUBLIC_MANIFEST_SHA, prepare_batch,
                             prepare_public, public_evidence_url, read_public_manifest, verify_graphs, verify_loaded)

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
    for name in ("Probe/Probe.csproj", "Probe/Program.cs", "Probe/StartupHook.cs", "Probe/TenantRoleProbe.cs",
                 "Probe/AuditParameterProbe.cs", "audit-parameters.sql", "verify_audit_parameters.py", "snapshot.sql",
                 "Probe/AuditRollbackProbe.cs", "audit-rollback.sql", "verify_audit_rollback.py",
                 "tenant-audit-owners.sql", "verify_tenant_audit.py", "verify-r5.py", "verify_packages.py", "../../README.md",
                 "../src/MultipleDbContextEfCoreDemo.Core/MultipleDbContextEfCoreDemo.Core.csproj",
                 "../src/MultipleDbContextEfCoreDemo.Migrator/MultipleDbContextEfCoreDemo.Migrator.csproj",
                 "../src/MultipleDbContextEfCoreDemo.EntityFrameworkCore/MultipleDbContextEfCoreDemo.EntityFrameworkCore.csproj",
                 "../src/MultipleDbContextEfCoreDemo.EntityFrameworkCore/EntityFrameworkCore/SampleConnectionStringResolver.cs"):
        path = (HERE / name).resolve()
        dest = run / "candidate-files" / path.relative_to(SAMPLE.parent)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    shared = run / "candidate-files/samples_validation"
    shared.mkdir()
    for name in ("__init__.py", "packages.py"):
        shutil.copyfile(SAMPLE.parents[1] / "samples_validation" / name, shared / name)
    inputs = {str(path.relative_to(run / "candidate-files")): sha256(path.read_bytes()).hexdigest()
              for path in (run / "candidate-files").rglob("*") if path.is_file()}
    (run / "candidate-files-sha256.json").write_text(json.dumps(inputs, indent=2) + "\n")


def verify_database(lines, migrations, kind, inserted):
    database_rows = [line.split("|")[1:] for line in lines if line.startswith("MIGRATION|")]
    check(database_rows == [[item, EF_VERSION] for item in migrations],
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


def db07_observations(events, observation, fields, expected_keys):
    by_key = {}
    for row in events.get(observation, []):
        key = tuple(row.get(field) for field in fields)
        by_key.setdefault(key, []).append(row)
    for key in expected_keys:
        label = "/".join((key[0].upper(), *key[1:]))
        check(key in by_key, f"DB-07 {label} 缺少 {observation} 回执。")
        check(len(by_key[key]) == 1, f"DB-07 {label} 重复记录 {observation} 回执。")
    check(len(by_key) == len(expected_keys), f"DB-07 含非预期的 {observation} 回执。")
    return {key: observations[0] for key, observations in by_key.items()}


def verify_db07_role_sql(sql, database, created_roles, updated_roles):
    phases = ("created", "own-updated", "after-a-to-b", "after-b-to-a")
    check(tuple(row.get("phase") for row in sql) == phases, "DB-07 角色 SQL 阶段或顺序不符。")
    for stage in sql:
        phase = stage["phase"]
        check(stage.get("database") == database,
              f'DB-07 {phase} 的 SQL 库应为 {database}，实际为 {stage.get("database")!r}。')
        expected = created_roles if phase == "created" else updated_roles
        rows = {}
        for row in stage.get("rows", []):
            rows.setdefault(row.get("Id"), []).append(row)
        missing_ids = [str(role["Id"]) for role in expected.values() if role["Id"] not in rows]
        check(not missing_ids, f"DB-07 {phase} 的 SQL 缺少本轮角色 ID {', '.join(missing_ids)}。")
        for role in expected.values():
            role_id = role["Id"]
            check(rows[role_id] == [role],
                  f"DB-07 {phase} 的 SQL 角色 ID {role_id} 行数、归属、名称或显示名不符。")
        check(len(rows) == len(expected), f"DB-07 {phase} 的 SQL 含非预期角色。")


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
    tenant_b = tenant.get("tenantId")
    check(type(tenant_b) is int and tenant_b > 0 and tenant.get("TenancyName"),
          "DB-07 租户 B 的 ID 或名称无效。")
    check(sum(line.startswith(f'TENANT|{tenant_b}|{tenant["TenancyName"]}|')
              and line.endswith("|1|0|shared") for line in snapshots["Default"]) == 1,
          "最终独立 SQL 缺少活动的共享租户 B。")

    sides = ("host", "a", "b")
    tenant_sides = ("a", "b")
    created = db07_observations(events, "db07-created", ("Side",), [(side,) for side in sides])
    own_updates = db07_observations(events, "db07-own-updated", ("Side",), [(side,) for side in tenant_sides])
    lists = [(side, "list") for side in sides]
    reads = [(side, "read-own") for side in tenant_sides]
    visibility = db07_observations(events, "db07-visible", ("Side", "operation"), lists + reads)
    operations = ([(side, "create") for side in sides] + lists + reads +
                  [(side, operation) for side in tenant_sides for operation in ("update-own", "update-other")])
    sessions = db07_observations(events, "db07-session", ("Side", "operation"), operations)

    tenant_a = created["a",].get("TenantId")
    check(type(tenant_a) is int and tenant_a > 0 and tenant_a != tenant_b, "DB-07 租户 A 的 ID 无效。")
    tenant_ids = {"host": None, "a": tenant_a, "b": tenant_b}
    role_fields = ("Id", "Name", "DisplayName")
    created_roles = {}
    for side in sides:
        observation = created[side,]
        role = {field: observation.get(field) for field in role_fields}
        role_id = role["Id"]
        check(type(role_id) is int and role_id > 0 and role["Name"] == f"{marker}-{side}" and
              isinstance(role["DisplayName"], str) and bool(role["DisplayName"]) and
              "TenantId" in observation and observation["TenantId"] == tenant_ids[side],
              f"DB-07 {side}/create 的角色 ID、标记、归属或显示名不符。")
        created_roles[side] = role | {"TenantId": tenant_ids[side]}
    check(len({role["Id"] for role in created_roles.values()}) == len(sides), "DB-07 三个角色的 ID 必须不同。")

    updated_roles = created_roles.copy()
    for side in tenant_sides:
        role = created_roles[side]
        update = own_updates[side,]
        display_name = update.get("DisplayName")
        check((update.get("Id"), update.get("Name")) == (role["Id"], role["Name"]) and
              isinstance(display_name, str) and bool(display_name) and display_name != role["DisplayName"],
              f"DB-07 {side}/update-own 的角色 ID、标记或新显示名不符。")
        updated_roles[side] = role | {"DisplayName": display_name}

    user_ids = {side: sessions[side, "create"].get("UserId") for side in sides}
    check(all(type(user_id) is int and user_id > 0 for user_id in user_ids.values()) and
          len(set(user_ids.values())) == len(sides), "DB-07 三个管理员的会话用户 ID 无效或重复。")
    service = sessions["host", "create"].get("service")
    check(isinstance(service, str) and bool(service), "DB-07 缺少角色服务的会话观测。")
    for (side, operation), session in sessions.items():
        tenant_id = tenant_ids[side]
        check(session.get("TenantId", "") == tenant_id and session.get("unitTenantId", "") == tenant_id and
              session.get("UserId") == user_ids[side] and session.get("database") == database and
              session.get("mayHaveTenant") is True and session.get("permission") == "Pages.Roles" and
              session.get("granted") is True and session.get("service") == service,
              f"DB-07 {side}/{operation} 的会话身份、目标库、租户过滤或角色服务权限不符。")

    for (side, operation), observation in visibility.items():
        roles = created_roles if operation == "list" else updated_roles
        expected = {field: roles[side][field] for field in role_fields}
        check(observation.get("visible") == [expected],
              f"DB-07 {side}/{operation} 的可见角色 ID、标记、显示名或数量不符。")

    denied = events.get("db07-target-invisible", [])
    check([row.get("Side") for row in denied] == list(tenant_sides), "DB-07 缺少双向目标不可见回执。")
    for row, target_side in zip(denied, reversed(tenant_sides)):
        side = row["Side"]
        target = updated_roles[target_side]
        error = row.get("error")
        check((row.get("TenantId"), row.get("Id"), row.get("Name")) ==
              (tenant_ids[side], target["Id"], target["Name"]) and isinstance(error, str) and
              error.splitlines()[:1] == [f'Abp.AbpException: There is no role with id: {target["Id"]}'],
              f'DB-07 {side}/update-other 缺少对方角色 ID {target["Id"]} 的目标不可见结果。')

    sql = events.get("db07-sql", [])
    verify_db07_role_sql(sql, database, created_roles, updated_roles)
    return {"database": database, "marker": marker, "tenantB": tenant, "sessions": events["db07-session"],
            "created": events["db07-created"], "visible": events["db07-visible"],
            "ownUpdates": events["db07-own-updated"], "invisibleTargets": denied, "roleSql": sql}


def run_databases(run, env, capture, artifacts, dotnet, inventory, suffix, mode, *, local_outputs=None):
    local = local_outputs is not None
    name = "r5-dbcontext-target-" + suffix.lower().replace("_", "-")
    databases = {kind: f"R5DbTarget_{kind}_{suffix}" for kind in ("Default", "Second")}
    marker = "db07-" + suffix.replace("_", "") if mode == "db07" else "r5-target-" + suffix
    password = "R5!" + secrets.token_urlsafe(32)
    env["MSSQL_SA_PASSWORD"] = password
    env["DBCONTEXT_SAMPLE_MARKER"] = marker
    (run / "inputs.json").write_text(json.dumps(
        {"databases": databases, "marker": marker, "container": name, "image": IMAGE}, indent=2) + "\n")
    password_input = '$(cat /run/secrets/sts-sa)' if local else '$MSSQL_SA_PASSWORD'
    sqlcmd = ["docker", "exec", "-i", name, "sh", "-c",
              f'SQLCMDPASSWORD="{password_input}" exec /opt/mssql-tools18/bin/sqlcmd '
              '-S localhost -U sa -C -b -h -1 -W -l 3 -d "$1"', "_"]

    def loaded(label, entry):
        if local:
            verify_loaded(run, label, inventory[entry], shared_version="10.0.16")
        else:
            verify_loaded(run, label, inventory[entry])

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

    def entry_path(entry):
        return local_outputs[entry] if local else artifacts / "bin" / entry / "release"

    def run_entry(label, entry, *args):
        output = entry_path(entry)
        observer = entry_path(PROBE) / f"{PROBE}.dll"
        local_env = {
            "DOTNET_STARTUP_HOOKS": str(observer),
            "DBCONTEXT_SAMPLE_ASSEMBLIES": str(run / f"{label}-assemblies.json"),
            "DOTNET_HOST_TRACE": "1",
            "DOTNET_HOST_TRACEFILE": str(run / f"{label}-host.log"),
        }
        return capture(label, [dotnet, f"{entry}.dll", *args], cwd=output, extra_env=local_env, expected=None)

    sample = run / "db05-migrator/MultipleDbContextEfCoreDemo/aspnet-core" if local else SAMPLE
    migrations = sample / "src/MultipleDbContextEfCoreDemo.EntityFrameworkCore/Migrations"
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
        if local:
            from samples_validation.servicing_sql import instance
            from contextlib import ExitStack
            stack = ExitStack()
            stack.enter_context(instance(capture, IMAGE, name, "du.samples.db05", suffix, password))
        else:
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
        loaded("migrator-first", MIGRATOR)
        for kind, rows in first.items():
            verify_database(rows, migration_ids[kind], kind, None)

        if mode == "tenant-audit":
            from verify_tenant_audit import SCENARIOS, read_administrators, swap_failed_owner

            database = databases["Default"]
            query = (f':setvar Marker "{marker}"\n' + (HERE / "audit-rollback.sql").read_text()
                     + (HERE / "tenant-audit-owners.sql").read_text())
            (run / "tenant-audit.sql").write_text(query)

            def tenant_sql(stage):
                capture("tenant-audit-sql-" + stage, [*sqlcmd, database], data=query, input_label="tenant-audit.sql")

            def tenant_probe(label, *args):
                code, log = run_entry(label, PROBE, "tenant-audit", *args)
                check(code == 0, f"{label} 退出 {code}。")
                verify_loaded(run, label, inventory[PROBE])
                return log

            setup = tenant_probe("tenant-audit-prepare", "prepare")
            _, owners = read_administrators(setup)
            tenant_sql("before")
            for side, outcome in SCENARIOS:
                key = f"{side}-{outcome}"
                tenant_probe("tenant-audit-probe-" + key, side, outcome, *owners[side])
                tenant_sql(key)

            verify = [sys.executable, "-B", str(HERE / "verify_tenant_audit.py"), str(run), database, marker]
            final = run / "tenant-audit-sql-b-rollback.log"
            _, checked = capture("tenant-audit-check", [*verify, str(final)])
            report = json.loads(checked)
            tag = marker + "-b-rollback"
            wrong = run / "tenant-audit-wrong-owner.log"
            wrong.write_text(swap_failed_owner(final.read_text(), tag, owners["b"], owners["a"]))
            _, diagnosis = capture("tenant-audit-wrong-owner-check", [*verify, str(wrong)], expected=1)
            expected, actual = owners["b"], owners["a"]
            check(f"{tag} 审计身份不符：期望租户 {expected[0]}、用户 {expected[1]}，"
                  f"实际租户 {actual[0]}、用户 {actual[1]}。" in diagnosis, "错归属副本没有命中预期诊断。")
            report["migrationCounts"] = {kind: len(ids) for kind, ids in migration_ids.items()}
            (run / "assertions.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            return

        if mode == "audit-rollback":
            database = databases["Default"]
            query = f':setvar Marker "{marker}"\n' + (HERE / "audit-rollback.sql").read_text()
            def read_sql(stage):
                capture("rollback-sql-" + stage, [*sqlcmd, database], data=query, input_label="audit-rollback.sql")

            read_sql("before")
            for scenario in ("commit", "rollback"):
                label = "probe-" + scenario
                code, _ = run_entry(label, PROBE, "audit-rollback", scenario)
                read_sql(scenario)
                check(code == 0, f"{scenario} 受审 Person 调用失败。")
                verify_loaded(run, label, inventory[PROBE])

            verify = [sys.executable, "-B", str(HERE / "verify_audit_rollback.py"), database, marker,
                      str(run / "rollback-sql-before.log"), str(run / "rollback-sql-commit.log")]
            logs = [str(run / "probe-commit.log"), str(run / "probe-rollback.log")]
            final = run / "rollback-sql-rollback.log"
            _, output = capture("rollback-check", [*verify, str(final), *logs])
            report = json.loads(output)
            missing = run / "rollback-missing-audit.log"
            missing.write_text("\n".join(line for line in final.read_text().splitlines()
                                         if not (line.startswith("AUDIT|") and marker + "-rollback" in line)) + "\n")
            _, negative = capture("rollback-missing-check", [*verify, str(missing), *logs], expected=1)
            check(f"{marker}-rollback 应有一条审计记录，实得 0 条。" in negative, "缺少失败审计的反例未命中预期断言。")
            report["migrationCounts"] = {kind: len(ids) for kind, ids in migration_ids.items()}
            (run / "assertions.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            return

        if mode in ("audit", "audit-zh"):
            database = databases["Default"]
            query = (HERE / "audit-parameters.sql").read_text()
            def read_audit(stage, search_marker):
                capture(stage, [*sqlcmd, database], data=f':setvar Marker "{search_marker}"\n' + query,
                        input_label=f"audit-parameters.sql (Marker={search_marker})")

            read_audit("audit-before", marker)
            code, _ = run_entry("probe", PROBE, "audit-zh" if mode == "audit-zh" else "audit-parameters")
            check(code == 0, "审计参数 Probe 失败。")
            loaded("probe", PROBE)
            read_audit("audit-after", marker)
            verify = [sys.executable, "-B", str(HERE / "verify_audit_parameters.py"), database,
                      marker, str(run / "probe.log"), str(run / "audit-before.log")]
            if mode == "audit-zh":
                verify.append("--chinese")
            _, output = capture("audit-check", [*verify, str(run / "audit-after.log")])
            report = json.loads(output)
            read_audit("audit-missing", marker + "-missing")
            _, negative = capture("audit-missing-check", [*verify, str(run / "audit-missing.log")], expected=1)
            check(f"{marker}-1024 应读回一条审计记录，实得 0 条。" in negative, "缺行对照未命中本轮预期断言。")
            report["migrationCounts"] = {kind: len(ids) for kind, ids in migration_ids.items()}
            (run / "assertions.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            return

        if mode == "db07":
            code, output = run_entry("probe", PROBE, "tenant-roles")
            final = snapshot("tenant-roles-final")
            check(code == 0, "DB-07 定向入口失败。")
            loaded("probe", PROBE)
            check(final["Second"] == first["Second"], "DB-07 第二库快照在角色操作后发生变化。")
            report = verify_tenant_roles(output, final, databases["Default"], marker)
            report["migrationCounts"] = {kind: len(ids) for kind, ids in migration_ids.items()}
            (run / "assertions.json").write_text(json.dumps(report, indent=2) + "\n")
            return

        code, output = run_entry("probe", PROBE)
        before = snapshot("before-rerun")
        check(code == 0, "定向入口失败。")
        loaded("probe", PROBE)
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
        loaded("migrator-rerun", MIGRATOR)
        check(before == after, "同一对库的重跑前后 SQL 快照不同。")
        for kind, rows in after.items():
            verify_database(rows, migration_ids[kind], kind, business[kind])
        (run / "assertions.json").write_text(json.dumps({
            "migrationCounts": {kind: len(ids) for kind, ids in migration_ids.items()},
            "businessRows": business, "scenarios": scenarios, "sameSqlSnapshotsBeforeAndAfterRerun": True
        }, indent=2) + "\n")
    finally:
        if local:
            stack.close()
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
                "--write-out", "%{http_code} %{url_effective}\n", "-o", str(run / filename),
                public_evidence_url(filename)])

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


def validate(run, work, dotnet, batch, manifest, mode, servicing=None, expected_sha=None):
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

    if servicing:
        from samples_validation.servicing import build
        from verify_packages import inspect_assemblies
        inventory = {}
        paths = set()
        graphs = run / "graphs"
        outputs = {}
        for entry, role in ((MIGRATOR, "db05-migrator"), (PROBE, "db05-probe")):
            publish, rows = build(run / role, servicing, expected_sha, role, dotnet)
            outputs[entry] = publish
            (graphs / entry).mkdir(parents=True)
            inventory[entry] = rows
            paths.update(asset["packagePath"] for row in rows.values() for asset in row["selectedAssets"].values())
        inspect_assemblies(graphs, run, paths, inventory, capture, dotnet, outputs[PROBE])
        return run_databases(run, env, capture, None, dotnet, inventory, run.name.removeprefix("run-"),
                             mode, local_outputs=outputs)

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
    run_databases(run, env, capture, artifacts, dotnet, inventory, run.name.removeprefix("run-"), mode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--servicing", type=Path, help="显式本地预验清单，仅 db05")
    parser.add_argument("--servicing-sha256", help="清单的独立 SHA-256")
    inputs.add_argument("--batch", type=Path, help="使用包含 manifest.json、candidates 和 carry 的本地冻结目录")
    inputs.add_argument("--manifest", type=Path, help="使用已下载的公开签后清单，仍校验其固定 SHA-256")
    parser.add_argument("--mode", choices=("db05", "db07", "audit", "audit-zh", "audit-rollback", "tenant-audit"), default="db05",
                        help="db05 验证双库仓储，db07 验证角色隔离，audit 与 audit-zh 分别验证 ASCII 和中文参数边界，audit-rollback 验证业务回滚与失败审计，tenant-audit 验证两租户审计归属")
    parser.add_argument("--dotnet", default="dotnet")
    args = parser.parse_args()
    if bool(args.servicing) != bool(args.servicing_sha256) or (args.servicing and args.mode != "db05"):
        parser.error("本地预验仅允许 db05，须同时提供本地清单和外部摘要。")
    if args.mode != "db05" and args.batch is not None:
        parser.error("角色隔离和审计验收使用公开包。")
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
            validate(run, work, dotnet, args.batch, args.manifest, args.mode, args.servicing, args.servicing_sha256)
    except Exception as error:
        (run / "outcome.txt").write_text(f"failed: {error}\n")
        raise
    else:
        (run / "outcome.txt").write_text("passed\n")


if __name__ == "__main__":
    main()

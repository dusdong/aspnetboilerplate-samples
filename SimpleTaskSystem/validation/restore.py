"""在新的隔离 SQL Server 中复跑备份、恢复、对账与补录。"""
import argparse
from pathlib import Path
from lab import Lab, command, original, require, upgraded, write
from reconcile import plan


def api_matches(api, sql):
    keys = [("id", "Id"), ("description", "Description"), ("state", "State"), ("assignedUserId", "AssignedUserId")]
    normalize = lambda rows, cols: sorted(tuple(row[k] for k in cols) for row in rows)
    require(normalize(api, [a for a, _ in keys]) == normalize(sql, [b for _, b in keys]), "GetTasks 与独立 SQL 不符")


def run(lab):
    db = lab.db
    target = db + "_restore"
    old, new = lab.run + "-old", lab.run + "-new"
    lab.migrate("original")
    with lab.host("original", db):
        owner = lab.login()
        lab.create(old, owner)
        api = lab.tasks()
    backup = lab.snapshot(db, "backup")
    original(backup)
    api_matches(api, backup["tasks"])
    seed, = backup["tasks"]
    require((seed["Description"], seed["State"], seed["AssignedUserId"]) == (old, 1, owner), "备份任务不符")
    path = "/var/opt/mssql/data/" + db + ".bak"
    lab.sql("master", f"BACKUP DATABASE [{db}] TO DISK=N'{path}' WITH COPY_ONLY,CHECKSUM")
    verify = lab.sql("master", f"RESTORE VERIFYONLY FROM DISK=N'{path}' WITH CHECKSUM")
    sets = lab.query("msdb", f"""SELECT backup_set_uuid,database_name,is_copy_only,has_backup_checksums,
        first_lsn,last_lsn,backup_start_date,backup_finish_date FROM dbo.backupset WHERE database_name=N'{db}'""")
    require(len(sets) == 1 and sets[0]["is_copy_only"] and sets[0]["has_backup_checksums"], "备份集不符")
    digest = command(["docker", "exec", lab.name, "sha256sum", path]).split()[0]
    write(lab.out / "media.json", {"backupSet": sets[0], "sha256": digest, "verifyOnly": verify})
    lab.migrate("r5")
    migrated = lab.snapshot(db, "upgraded")
    upgraded(backup, migrated)
    require(backup["tasks"] == migrated["tasks"], "迁移改变备份任务")
    with lab.host("r5", db):
        require(lab.login() == owner, "升级账号不符")
        lab.complete(seed["Id"])
        lab.create(new, owner)
        api = lab.tasks()
    source = lab.snapshot(db, "source")
    api_matches(api, source["tasks"])
    logical = {f["type_desc"]: f["name"] for f in backup["files"]}
    lab.sql("master", f"""IF DB_ID(N'{target}') IS NOT NULL THROW 50001,'Restore target exists',1;
RESTORE DATABASE [{target}] FROM DISK=N'{path}' WITH
MOVE N'{logical['ROWS']}' TO N'/var/opt/mssql/data/{target}.mdf',
MOVE N'{logical['LOG']}' TO N'/var/opt/mssql/data/{target}.ldf', CHECKSUM, RECOVERY""")
    with lab.host("original", target):
        require(lab.login() == owner, "补录账号不符")
        api = lab.tasks()
        restored = lab.snapshot(target, "before")
        api_matches(api, restored["tasks"])
        before = plan(backup, source, restored)
        write(lab.out / "plan-before.json", before)
        require([r["action"] for r in before["items"]] == ["更新", "创建"], "首次差异不符")
        lab.complete(before["items"][0]["target"]["Id"])
        lab.create(new, owner)
        require(lab.login() == owner, "新会话账号不符")
        api = lab.tasks()
    final_source = lab.snapshot(db, "source-final")
    final_target = lab.snapshot(target, "after")
    require(final_source["tasks"] == source["tasks"], "升级侧停写快照已改变")
    api_matches(api, final_target["tasks"])
    after = plan(backup, final_source, final_target)
    write(lab.out / "plan-after.json", after)
    require(len(final_target["tasks"]) == 2 and after["pending"] == 0, "终态仍有差异")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(mode=0o700)
    with Lab("restore", args.build, args.out.resolve()).start() as lab:
        run(lab)
    print("首次 1 项更新、1 项创建；补录后 0 项")

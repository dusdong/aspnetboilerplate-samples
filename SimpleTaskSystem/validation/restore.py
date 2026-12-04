"""在新的隔离 SQL Server 中复跑备份、恢复、对账与补录。"""
import argparse
from pathlib import Path
from lab import TASK_ROWS, Lab, command, original, require, upgraded, write
from reconcile import plan


def api_matches(api, sql):
    keys = [("id", "Id"), ("description", "Description"), ("state", "State"), ("assignedUserId", "AssignedUserId")]
    normalize = lambda rows, cols: sorted(tuple(row[k] for k in cols) for row in rows)
    require(normalize(api, [a for a, _ in keys]) == normalize(sql, [b for _, b in keys]), "GetTasks 与独立 SQL 不符")


def resume_tasks(report, complete, create):
    for item in report["items"]:
        action = item["action"]
        if action == "更新":
            complete(item["target"]["Id"])
        elif action == "创建":
            row = item["source"]
            create(row["Description"], row["AssignedUserId"])
        else:
            require(action == "一致", f"未知任务操作 {action}")


def fresh_read(lab, owner):
    require(lab.login() == owner, "新会话账号不符")
    return lab.tasks()


class CreateConfirmationWithheld(Exception):
    """模拟采集方已见证提交，但接续方尚未收到创建确认。"""


def interrupting_create(lab, target, marker, user):
    lab.create(marker, user)
    committed = lab.snapshot(target, "create-committed")
    rows = [r for r in committed["tasks"] if r["Description"] == marker]
    require(len(rows) == 1 and rows[0]["AssignedUserId"] == user and rows[0]["State"] == 1,
            marker + " 创建中断点缺少唯一已提交任务")
    raise CreateConfirmationWithheld()


def prepare_id_gap(lab, restored, source_id):
    db = lab.db + "_restore"
    database, = restored["database"]
    require(database["name"] == db, "自增准备须使用本轮恢复库")
    query = "SELECT CAST(IDENT_CURRENT('dbo.AppTasks') AS bigint) AS currentId, COUNT_BIG(*) AS taskCount FROM dbo.AppTasks"
    before, = lab.query(db, query)
    require(before["taskCount"] == len(restored["tasks"]) == 1, "自增准备前应只有备份任务")
    new_seed = max(before["currentId"], source_id) + 1
    lab.sql(db, f"""IF DB_NAME() <> N'{db}' OR NOT EXISTS (
        SELECT 1 FROM sys.database_recovery_status WHERE database_id=DB_ID() AND database_guid='{database["guid"]}')
        THROW 50002,'Restore database identity mismatch',1;
        DBCC CHECKIDENT ('dbo.AppTasks', RESEED, {new_seed}) WITH NO_INFOMSGS""")
    after, = lab.query(db, query)
    rows = lab.query(db, TASK_ROWS)
    write(lab.out / "id-gap.json", {"database": database, "sourceNewId": source_id, "requestedSeed": new_seed,
          "before": dict(before, tasks=restored["tasks"]), "after": dict(after, tasks=rows)})
    require(after["currentId"] == new_seed and after["taskCount"] == before["taskCount"]
            and rows == restored["tasks"], "恢复库自增准备读数或任务行不符")


def run(lab, interrupted=False, different_ids=False, stop_after_create=False):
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
    with lab.host("original", target, "update" if stop_after_create else None):
        require(lab.login() == owner, "补录账号不符")
        api = lab.tasks()
        restored = lab.snapshot(target, "before")
        api_matches(api, restored["tasks"])
        before = plan(backup, source, restored)
        write(lab.out / "plan-before.json", before)
        require([r["action"] for r in before["items"]] == ["更新", "创建"], "首次差异不符")
        if different_ids:
            prepare_id_gap(lab, restored, before["items"][1]["source"]["Id"])
        lab.complete(before["items"][0]["target"]["Id"])
        if interrupted:
            committed = lab.snapshot(target, "update-committed")
            rows = committed["tasks"]
            require(len(rows) == 1 and rows[0]["Id"] == seed["Id"] and rows[0]["Description"] == old
                    and rows[0]["State"] == 2 and rows[0]["AssignedUserId"] == owner,
                    "中断点应只含已完成的原任务")
        else:
            row = before["items"][1]["source"]
            lab.create(row["Description"], row["AssignedUserId"])
            api = fresh_read(lab, owner)

    if interrupted:
        with lab.host("original", target, "create" if stop_after_create else None):
            require(lab.login() == owner, "接续账号不符")
            fresh_source = lab.snapshot(db, "source-resumed")
            fresh_target = lab.snapshot(target, "target-resumed")
            require(fresh_source["tasks"] == source["tasks"], "接续前升级侧停写快照已改变")
            middle = plan(backup, fresh_source, fresh_target)
            write(lab.out / "plan-resumed.json", middle)
            require(middle["pending"] == 1 and [i["action"] for i in middle["items"]] == ["一致", "创建"],
                    "接续清单应只剩一笔创建")
            if stop_after_create:
                try:
                    resume_tasks(middle, lab.complete, lambda marker, user: interrupting_create(lab, target, marker, user))
                except CreateConfirmationWithheld:
                    pass  # 此段直接结束 Host；下一段重新登录、从数据库决定操作。
                else:
                    raise ValueError("创建确认未中断")
            else:
                resume_tasks(middle, lab.complete, lab.create)
                api = fresh_read(lab, owner)
    if stop_after_create:
        with lab.host("original", target, "resume"):
            require(lab.login() == owner, "第三段会话账号不符")
            source_now = lab.snapshot(db, "source-after-create")
            target_now = lab.snapshot(target, "target-after-create")
            require(source_now["tasks"] == source["tasks"], "第三段升级侧停写快照已改变")
            resumed = plan(backup, source_now, target_now)
            write(lab.out / "plan-after-create.json", resumed)
            require(resumed["pending"] == 0, "创建后接续仍有待办")
            resume_tasks(resumed, lab.complete, lab.create)
            api = lab.tasks()
    final_source = lab.snapshot(db, "source-final")
    final_target = lab.snapshot(target, "after")
    require(final_source["tasks"] == source["tasks"], "升级侧停写快照已改变")
    api_matches(api, final_target["tasks"])
    after = plan(backup, final_source, final_target)
    write(lab.out / "plan-after.json", after)
    require(len(final_target["tasks"]) == 2 and after["pending"] == 0, "终态仍有差异")
    if different_ids:
        ids = [{"marker": i["marker"], "sourceId": i["source"]["Id"], "restoredId": i["target"]["Id"]}
               for i in after["items"]]
        write(lab.out / "task-ids.json", {"backupId": seed["Id"], "pairs": ids})
        require(ids[1]["sourceId"] != ids[1]["restoredId"], new + " 两库实得的新任务 ID 相同")
    if interrupted:
        task_path = "/api/services/app/Task/"
        writes = [h for h in lab.http if h["database"] == target and h["path"].startswith(task_path)
                  and h["method"] != "GET"]
        require([(h["mode"], h["method"], h["path"], h["status"]) for h in writes] == [
            ("original", "PUT", task_path + "UpdateTask", 200),
            ("original", "POST", task_path + "CreateTask", 200)], "恢复库整轮任务写入次数或结果不符")
        require(writes[0]["hostPid"] != writes[1]["hostPid"], "两段写入应由不同 Host 执行")
        write(lab.out / "handoff.json", {"database": target, "operatorId": owner, "writes": writes,
              "pending": [before["pending"], middle["pending"], after["pending"]]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--interrupt-after-update", action="store_true", help="更新提交后结束 Host，重启后按新清单接续")
    parser.add_argument("--different-task-ids", action="store_true", help="在中断接续演练中推进恢复库自增计数，核对两库新 ID 不同")
    parser.add_argument("--interrupt-after-create", action="store_true", help="在分段演练的创建提交后暂扣确认，再启动第三段")
    args = parser.parse_args()
    if args.different_task_ids and not args.interrupt_after_update:
        parser.error("--different-task-ids 需要 --interrupt-after-update")
    if args.interrupt_after_create and not args.interrupt_after_update:
        parser.error("--interrupt-after-create 需要 --interrupt-after-update")
    args.out.mkdir(mode=0o700)
    with Lab("restore", args.build, args.out.resolve()).start() as lab:
        run(lab, args.interrupt_after_update, args.different_task_ids, args.interrupt_after_create)
    if args.interrupt_after_create:
        from check_create_handoff import verify
        print(verify(args.out))
    print("三次待办数为 2 → 1 → 0" if args.interrupt_after_update else "首次 1 项更新、1 项创建；补录后 0 项")

"""仅在当次环回容器中运行样例。SQL 读数使用独立 sqlcmd 连接。"""
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, build_opener, ProxyHandler

IMAGE = "mcr.microsoft.com/mssql/server@sha256:0ec7739e1c5ec2f57861facbe1f2b74f1d3e147c7c97edf91eeea920c5944d9c"
SAMPLE = Path(__file__).resolve().parents[1]
ARCHIVED_EF = "10.0.15"
CURRENT_EF = "10.0.16"
MIGRATION_ID = "20261203100303_R5SqlServerModelAlignment"
TASK_ROWS = "SELECT Id,Description,State,AssignedUserId,CreationTime FROM AppTasks ORDER BY Id"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def command(args, **kwargs):
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE, **kwargs).stdout.strip()


class Lab:
    def __init__(self, kind, build, out):
        self.run = kind + secrets.token_hex(6)
        self.name = "sts-" + self.run
        self.db = "STS_" + self.run
        self.build = build.resolve()
        self.out = out
        self.password = secrets.token_hex(20) + "aA!"
        self.identity = {"run": self.run, "image": IMAGE, "container": self.name, "database": self.db,
                         "entries": {}, "processes": []}
        self.http = []
        self.task_attempts = []
        self.opener = build_opener(ProxyHandler({}))

    @contextmanager
    def start(self):
        cid = command(["docker", "run", "-d", "--platform", "linux/amd64", "--name", self.name,
                       "-p", "127.0.0.1::1433", "-e", "ACCEPT_EULA=Y", "-e", "MSSQL_SA_PASSWORD", IMAGE],
                      env=os.environ | {"MSSQL_SA_PASSWORD": self.password})
        try:
            self.port = command(["docker", "port", cid, "1433/tcp"]).split(":")[-1]
            for _ in range(75):
                try:
                    self.identity["sqlVersion"] = self.sql("master", "SELECT SERVERPROPERTY('ProductVersion')")
                    break
                except subprocess.CalledProcessError:
                    time.sleep(1)
            require(self.identity.get("sqlVersion", "").startswith("16."), "SQL Server 2022 就绪失败")
            yield self
        finally:
            command(["docker", "rm", "-fv", cid])
            self.identity["containerRemoved"] = not command(
                ["docker", "ps", "-a", "--filter", "id=" + cid, "--format", "{{.ID}}"])
            write(self.out / "environment.json", self.identity)
            write(self.out / "http.json", self.http)

    def sql(self, db, statement):
        return command(["docker", "exec", "-i", self.name, "sh", "-c",
                        'export SQLCMDPASSWORD="$MSSQL_SA_PASSWORD"; exec /opt/mssql-tools18/bin/sqlcmd '
                        '-S localhost -U sa -C -l 2 -b -h -1 -W -w 10000 -d "$1"', "sh", db],
                       input="SET NOCOUNT ON;\n" + statement + "\nGO\n", stderr=subprocess.PIPE)

    def query(self, db, statement):
        # 分块传输 SQL 生成的 UTF-16LE 原文，避免 sqlcmd 显示宽度与编码转换丢失长列。
        query = f"""DECLARE @bytes varbinary(max) = CONVERT(varbinary(max), COALESCE((
{statement} FOR JSON PATH, INCLUDE_NULL_VALUES), N'[]'));
DECLARE @n int=1;
WHILE @n <= DATALENGTH(@bytes)
BEGIN
 SELECT CONVERT(varchar(240), SUBSTRING(@bytes,@n,120),2);
 SET @n += 120;
END;"""
        return json.loads(bytes.fromhex(self.sql(db, query)).decode("utf-16-le"))

    def snapshot(self, db, name):
        queries = {
            "database": """SELECT DB_NAME() name, database_guid guid, family_guid family
                FROM sys.database_recovery_status WHERE database_id=DB_ID()""",
            "files": "SELECT name,type_desc,physical_name FROM sys.database_files ORDER BY file_id",
            "migrations": "SELECT MigrationId,ProductVersion FROM __EFMigrationsHistory ORDER BY MigrationId",
            "column": """SELECT TYPE_NAME(user_type_id) type,max_length FROM sys.columns
                WHERE object_id=OBJECT_ID('AbpAuditLogs') AND name='Parameters'""",
            "operator": """SELECT Id,TenantId,UserName FROM AbpUsers
                WHERE UserName=N'admin' AND TenantId IS NULL AND IsActive=1 AND IsDeleted=0""",
            "tasks": TASK_ROWS,
            "logins": """SELECT Id,TenantId,UserId,UserNameOrEmailAddress,Result,CreationTime
                FROM AbpUserLoginAttempts ORDER BY Id""",
        }
        data = {key: self.query(db, query) for key, query in queries.items()}
        write(self.out / (name + ".json"), data)
        return data

    def entry(self, mode, role):
        version = "net8.0" if mode == "original" else "net10.0"
        name = "SimpleTaskSystem." + role
        folder = self.build / (mode + "-" + role) / "aspnet-core/src" / name / "bin/Release" / version
        dll = folder / (name + ".dll")
        deps = read(folder / (name + ".deps.json"))["libraries"]
        core = "Abp/9.1.0" if mode == "original" else "Du.Abp/10.5.4"
        require(core in deps, f"{dll.name} 缺少 {core}")
        libs = {key: item.get("sha512") for key, item in deps.items()
                if key.lower().startswith(("abp/", "abp.", "du.abp")) and item["type"] == "package"}
        assets = read(folder.parents[2] / "obj/project.assets.json")
        for key, package_hash in libs.items():
            package_path = deps[key]["path"]
            metadata_path = next(Path(root) / package_path / ".nupkg.metadata"
                                 for root in assets["packageFolders"]
                                 if (Path(root) / package_path / ".nupkg.metadata").is_file())
            metadata = read(metadata_path)
            require(metadata["source"] == "https://api.nuget.org/v3/index.json"
                    and "sha512-" + metadata["contentHash"] == package_hash, key + " 包来源或摘要不符")
        self.identity["entries"][mode + "-" + role] = {
            "entry": dll.name, "sha256": hashlib.sha256(dll.read_bytes()).hexdigest(),
            "tfm": version, "packageSource": "https://api.nuget.org/v3/index.json", "packages": libs}
        runner = os.environ.get("STS_DOTNET8", "dotnet") if mode == "original" else "dotnet"
        return [runner, dll.name], folder

    def env(self, db):
        return os.environ | {"ConnectionStrings__Default":
            f"Server=127.0.0.1,{self.port};Database={db};User ID=sa;Password={self.password};TrustServerCertificate=True;"}

    def migrate(self, mode):
        args, folder = self.entry(mode, "Migrator")
        code = subprocess.run([*args, "-q"], cwd=folder, env=self.env(self.db),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180).returncode
        self.identity["processes"].append({"mode": mode, "entry": "Migrator", "database": self.db, "exit": code})
        require(code == 0, f"{mode} Migrator 退出 {code}")

    @contextmanager
    def host(self, mode, db, stage=None):
        args, folder = self.entry(mode, "Web.Host")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        env = self.env(db) | {"Kestrel__Endpoints__Http__Url": self.url, "App__ServerRootAddress": self.url,
                              "Authentication__JwtBearer__SecurityKey": secrets.token_hex(32)}
        if mode == "observed":
            env.update(STS_AUDIT_MARKER=self.run, STS_AUDIT_OUTPUT=str(self.out / "server.jsonl"))
        self.token = None
        proc = subprocess.Popen(args, cwd=folder, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.context = {"database": db, "mode": mode, "hostPid": proc.pid}
        if stage:
            self.context["stage"] = stage
        try:
            for _ in range(100):
                require(proc.poll() is None, f"{mode} Host 提前退出 {proc.returncode}")
                try:
                    with self.opener.open(self.url + "/swagger/v1/swagger.json", timeout=2) as response:
                        if "/api/services/app/Task/GetTasks" in json.load(response)["paths"]:
                            break
                except URLError:
                    pass
                time.sleep(.4)
            else:
                raise ValueError("Host 未就绪")
            yield
        finally:
            self.token = None
            proc.terminate()
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            self.identity["processes"].append(dict(self.context, entry="Web.Host", exit=proc.returncode))

    def request(self, verb, path, data=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = Request(self.url + path, method=verb, headers=headers,
                      data=json.dumps(data).encode() if data is not None else None)
        attempt = None
        if "stage" in self.context and "/Task/" in path and verb != "GET":
            attempt = len(self.task_attempts) + 1
            self.task_attempts.append(dict(self.context, attempt=attempt, method=verb, path=path, request=data,
                                           marker=(data or {}).get("description", self.run + "-old")))
            write(self.out / "task-attempts.json", self.task_attempts)
        with self.opener.open(req, timeout=30) as response:
            raw = response.read()
            payload = json.loads(raw) if raw else {}
            require(payload.get("success", True), "业务失败 " + path)
            result = payload.get("result")
            item = dict(self.context, method=verb, path=path, status=response.status)
            if attempt is not None:
                item["attempt"] = attempt
            if path.endswith("/Authenticate"):
                item.update(userId=result["userId"])
            elif path.endswith("/GetCurrentLoginInformations"):
                item.update(userId=result["user"]["id"], userName=result["user"]["userName"],
                            tenantId=result["tenant"]["id"] if result["tenant"] else None)
            elif "/Task/" in path:
                item.update(request=data, result=result)
            self.http.append(item)
            return result

    def login(self):
        self.token = None
        # 仅对本进程新建的隔离容器使用样例种子账号。
        source = SAMPLE / "aspnet-core/src/SimpleTaskSystem.Core/Authorization/Users/User.cs"
        password = re.search(r'const string DefaultPassword\s*=\s*"([^"]+)"', source.read_text())[1]
        result = self.request("POST", "/api/TokenAuth/Authenticate",
                              {"userNameOrEmailAddress": "admin", "password": password})
        self.token = result["accessToken"]
        info = self.request("GET", "/api/services/app/Session/GetCurrentLoginInformations")
        require(info["tenant"] is None and info["user"]["id"] == result["userId"]
                and info["user"]["userName"] == "admin", "会话账号不符")
        return result["userId"]

    def tasks(self):
        return self.request("GET", "/api/services/app/Task/GetTasks?State=0")["tasks"]

    def create(self, desc, owner):
        result = self.request("POST", "/api/services/app/Task/CreateTask",
                              {"description": desc, "assignedUserId": owner})
        require(result is None, "CreateTask 意外返回内容")

    def complete(self, task_id):
        self.request("PUT", "/api/services/app/Task/UpdateTask", {"id": task_id, "state": 2})


def original(snapshot):
    require(len(snapshot["migrations"]) == 28 and all(m["ProductVersion"] == "8.0.1"
            for m in snapshot["migrations"]), "原版迁移历史不符")
    require(snapshot["column"] == [{"type": "nvarchar", "max_length": 2048}], "原版列定义不符")


def upgraded(before, after, *, ef_version=CURRENT_EF):
    original(before)
    require(before["database"] == after["database"], "升级未使用同一库")
    require(ef_version in (ARCHIVED_EF, CURRENT_EF), "未登记的 EF Core 版本")
    appended = {"MigrationId": MIGRATION_ID, "ProductVersion": ef_version}
    require(after["migrations"] == before["migrations"] + [appended], "升级迁移历史不符")
    require(after["column"] == [{"type": "nvarchar", "max_length": -1}], "升级列定义不符")

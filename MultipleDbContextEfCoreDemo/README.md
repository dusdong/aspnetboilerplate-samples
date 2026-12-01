# Multiple DbContext Demo

A sample project to show multiple Entity Framework Core DbContexts working together.

## R5 双库验收

本样例的 Core、Application、EntityFrameworkCore 和 Migrator 通过 `-p:R5Sample=true` 选择 `net10.0`、公开 R5 包和 EF Core SQL Server `10.0.15`。默认配置仍供现有 .NET 8 项目引用。运行连接字符串名为 `Default` 和 `Second`。普通仓储按 DbContext 选择数据库，`Person` 进入 `Default`，`Course` 进入 `Second`。

在本目录运行以下命令。准备 Python 3.9+、curl、.NET SDK `10.0.404`、`Microsoft.NETCore.App 10.0.15` 和 `Microsoft.AspNetCore.App 10.0.15`。自动验收使用支持 Linux AMD64 的 Docker 及本机预置的 SQL Server 镜像 `mcr.microsoft.com/mssql/server@sha256:0ec7739e1c5ec2f57861facbe1f2b74f1d3e147c7c97edf91eeea920c5944d9c`。可用 `--manifest` 指向已下载的发行校验附件，入口仍会核对其固定摘要。

```sh
python3 -B aspnet-core/validation/verify-r5.py --output /绝对路径/验收回执
```

入口从空 NuGet 缓存还原，在专用 SQL Server 中创建两个空库，运行 Migrator 首次迁移、仓储提交与异步读回、连接生命周期检查和同库重跑。退出 0 时，包和 DLL 对账以及按库 SQL 断言均通过。回执包含命令、进程退出码、程序集和 SQL 结果。临时产物、缓存、容器及其中的数据库自动回收。

也可将 `ConnectionStrings__Default`、`ConnectionStrings__Second` 分别配置到已有测试实例的两个专用空库，设置本轮唯一的 `DBCONTEXT_SAMPLE_MARKER`，并给 Migrator 和定向入口传入相同环境。用 `dotnet restore aspnet-core/validation/Probe/Probe.csproj -p:R5Sample=true --source https://api.nuget.org/v3/index.json` 还原，再用 `dotnet build aspnet-core/validation/Probe/Probe.csproj -p:R5Sample=true --no-restore -c Release` 生成两入口。分别在 Migrator 和 Probe 的 `bin/Release/net10.0` 输出目录执行 `dotnet MultipleDbContextEfCoreDemo.Migrator.dll -q` 与 `dotnet Probe.dll`，然后在同一对库重跑 Migrator。用 [snapshot.sql](aspnet-core/validation/snapshot.sql) 在两个库分别查询初始、迁移、写入和重跑状态。

## How To Run

* Open project in Visual Studio 2017+.
* Select MultipleDbContextEfCoreDemo.Web as start project.

### Run Migrations

* Open Package Manager Console, select MultipleDbContextEfCoreDemo.EntityFrameworkCore as default project.
* Run command to create first db migration file: **add-migration Added_Person_Entity -Context MultipleDbContextEfCoreDemoDbContext**
* Run command to create second db migration file: **add-migration Added_Course_Entity -Contex MultipleDbContextEfCoreDemoSecondDbContext**
* Run the ***.Migrator project** to apply the changes to the database.

### Run Application

* Run application with F5.
* You can see peole and course list.
* You can create a new person here.

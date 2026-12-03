# Multiple DbContext Demo

A sample project to show multiple Entity Framework Core DbContexts working together.

## R5 双库验收

本样例通过 `-p:R5Sample=true` 选择 `net10.0`、R5 Webhook `10.5.4` 批次和 EF Core SQL Server `10.0.15`。两个 Core 直接依赖和 Migrator 的日志适配器使用精确版本 `[10.5.4]`。默认入口沿用 `net8.0`、ABP `9.3.0` 和 EF Core SQL Server `8.0.7`。运行连接字符串名为 `Default` 和 `Second`。R5 普通仓储按 DbContext 选择数据库，`Person` 进入 `Default`，`Course` 进入 `Second`。

在本目录运行以下命令。准备 Python 3.9+、curl、.NET SDK `10.0.404`、`Microsoft.NETCore.App 10.0.15` 和 `Microsoft.AspNetCore.App 10.0.15`。自动验收使用支持 Linux AMD64 的 Docker 及本机预置的 SQL Server 镜像 `mcr.microsoft.com/mssql/server@sha256:0ec7739e1c5ec2f57861facbe1f2b74f1d3e147c7c97edf91eeea920c5944d9c`。

```sh
python3 -B aspnet-core/validation/verify-r5.py --output /绝对路径/公开验收回执
```

默认入口匿名取得固定签后材料，以两个独立 SHA-256 校验下载字节，并关联冻结批次 `6b9f93d3d7495f7c3783740034c2fa6c33734099f4024781c57f3b20875138a6`。使用已下载的同一份签后清单时，在上述命令追加 `--manifest /绝对路径/verified-downloads.json`，仍校验固定摘要，并匿名取得逐包证据。旧清单或不同摘要会在还原前失败。 [签后清单 `ed808d98bde4e4933b361932e486ce1ceeb1f5d31cf082b40abe84ad194c6911`](https://raw.githubusercontent.com/dusdong/du.aspnetboilerplate/cfb78d3f6dda8b209ad1f86193cfabb06c227a0f/docs/maintenance/r5-webhook-public-evidence/verified-downloads.json) · [逐包证据 `c681ada0785365c4efd445bfccb71e06316771241f0ceb508c2e6d6648683e68`](https://raw.githubusercontent.com/dusdong/du.aspnetboilerplate/cfb78d3f6dda8b209ad1f86193cfabb06c227a0f/docs/maintenance/r5-webhook-public-evidence/package-evidence.json)

入口从空缓存只用 nuget.org 还原。它分别对账 Probe 和 Migrator 的 6 个 `10.5.4` 包与 4 个沿用包、Provider、包内选中资产、Release 输出及进程实际加载的 DLL。在专用 SQL Server 中创建两个空库，运行 Migrator 首次迁移及种子、仓储提交与新上下文异步读回、连接生命周期检查和同库重跑。退出 0 时，各阶段 SQL 断言均通过。回执包含命令、进程退出码、程序集和独立 SQL 结果。临时产物、缓存、容器及其中的数据库自动回收。

复验制备方交接的本地冻结件时，在上述命令追加 `--batch /绝对路径/frozen-10.5.4` 并使用新的回执目录。入口将固定清单上的维护包映射到本地 `candidates` 和 `carry`，其余依赖来自 nuget.org。

也可将 `ConnectionStrings__Default`、`ConnectionStrings__Second` 分别配置到已有测试实例的两个专用空库，设置本轮唯一的 `DBCONTEXT_SAMPLE_MARKER`，并给 Migrator 和定向入口传入相同环境。用 `dotnet restore aspnet-core/validation/Probe/Probe.csproj -p:R5Sample=true --configfile /绝对路径/回执/NuGet.Config --no-http-cache` 及独立空包缓存还原，再用 `dotnet build aspnet-core/validation/Probe/Probe.csproj -p:R5Sample=true --no-restore -c Release` 生成两入口。分别在 Migrator 和 Probe 的 `bin/Release/net10.0` 输出目录执行 `dotnet MultipleDbContextEfCoreDemo.Migrator.dll -q` 与 `dotnet Probe.dll`，然后在同一对库重跑 Migrator。用 [snapshot.sql](aspnet-core/validation/snapshot.sql) 在两个库分别查询初始、迁移、写入和重跑状态。

复跑 v10.5.2 首轮公开包时，在独立 Samples 克隆检出 `f228feecfe55b2fa42bb76f5ab318026d8ebe83a`，按该提交的 README 运行原工具。它使用 [v10.5.2 校验附件](https://github.com/dusdong/du.aspnetboilerplate/releases/download/v10.5.2/R5-PACKAGE-CHECKSUMS.json)，SHA-256 为 `be08d2d354d71dcb09802f8161496f213ebdd257826ed5adbf6af77fe9000dd5`。原版对照使用 Samples `128c1ffa785b929fc61f710f8f6f01b25802084c`。该对照的 Course 仓储在工作单元中连到 Default，写入和读回均出现 SQL 208。[原版与首轮公开结果](https://github.com/dusdong/du.aspnetboilerplate/blob/d754f73ae0f7c7d0c69229965afc046d20474274/docs/validation/samples.md#45-r5-公开包双库实测)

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

# Multiple DbContext Demo

A sample project to show multiple Entity Framework Core DbContexts working together.

## R5 双库验收

本样例通过 `-p:R5Sample=true` 选择 `net10.0`、R5 Webhook `10.5.4` 批次和 EF Core SQL Server `10.0.16`。两个 Core 直接依赖和 Migrator 的日志适配器使用精确版本 `[10.5.4]`。默认入口沿用 `net8.0`、ABP `9.3.0` 和 EF Core SQL Server `8.0.7`。运行连接字符串名为 `Default` 和 `Second`。R5 普通仓储按 DbContext 选择数据库，`Person` 进入 `Default`，`Course` 进入 `Second`。

R5 的 SqlServer、Design、Tools 精确锁为 `[10.0.16]`。SqlServer 传递要求 Microsoft.Data.SqlClient 至少为 `6.1.8`，核验该版本。空库新写的迁移版本为 `10.0.16`。旧记录保持原值。复跑原 `10.0.15` 验收时使用 Samples 提交 `19de4d9f0c2caaeb69af31a52fe3633d37750c15` 的工程和验证器。原签后清单、`--batch` 的框架身份及共享运行时检查保持不变。

在本目录运行以下命令。准备 Python 3.9+、curl、.NET SDK `10.0.404`、`Microsoft.NETCore.App 10.0.15` 和 `Microsoft.AspNetCore.App 10.0.15`。自动验收使用支持 Linux AMD64 的 Docker 及本机预置的 SQL Server 镜像 `mcr.microsoft.com/mssql/server@sha256:0ec7739e1c5ec2f57861facbe1f2b74f1d3e147c7c97edf91eeea920c5944d9c`。

```sh
python3 -B aspnet-core/validation/verify-r5.py --output /绝对路径/公开验收回执
```

默认入口从固定提交的 raw.githubusercontent.com 原始文件地址匿名取得签后清单及逐包证据，两个 `download-*.log` 记录 HTTP 状态及最终地址，以两个独立 SHA-256 校验下载字节，并关联冻结批次 `6b9f93d3d7495f7c3783740034c2fa6c33734099f4024781c57f3b20875138a6`。使用已下载的同一份签后清单时，在上述命令追加 `--manifest /绝对路径/verified-downloads.json`，仍校验固定摘要，并匿名取得逐包证据。旧清单或不同摘要会在还原前失败。 [签后清单 `ed808d98bde4e4933b361932e486ce1ceeb1f5d31cf082b40abe84ad194c6911`](https://raw.githubusercontent.com/dusdong/du.aspnetboilerplate/cfb78d3f6dda8b209ad1f86193cfabb06c227a0f/docs/maintenance/r5-webhook-public-evidence/verified-downloads.json) · [逐包证据 `c681ada0785365c4efd445bfccb71e06316771241f0ceb508c2e6d6648683e68`](https://raw.githubusercontent.com/dusdong/du.aspnetboilerplate/cfb78d3f6dda8b209ad1f86193cfabb06c227a0f/docs/maintenance/r5-webhook-public-evidence/package-evidence.json)

入口从空缓存只用 nuget.org 还原。它分别对账 Probe 和 Migrator 的 6 个 `10.5.4` 包与 4 个沿用包、Provider、包内选中资产、Release 输出及进程实际加载的 DLL。在专用 SQL Server 中创建两个空库，运行 Migrator 首次迁移及种子、仓储提交与新上下文异步读回、单库异常回滚、连接生命周期检查和同库重跑。

`Default/Person` 和 `Second/Course` 各有一个成功场景和一个回滚场景。成功场景在独立工作单元中提交，独立 SQL 连接按原 ID 和本轮成功标记读到一行。回滚场景在新的 `RequiresNew` 工作单元中写入带另一标记的记录，在仓储实际使用的连接和事务内按库、表、ID 和标记确认一行，随后抛出预期异常。工作单元释放后，独立 SQL 快照应显示回滚标记零行，原成功记录仍为一行。两个库重跑 Migrator 后的快照须与重跑前一致。

退出 `0` 表示四个场景各取得一次所需观察，且迁移、种子和包断言通过。`probe.log` 保留事务内读数及异常，`before-rerun-Default.log` 和 `before-rerun-Second.log` 保留独立 SQL 终读，`assertions.json` 按场景汇总 ID、标记和行数。回执同时保留命令、进程退出码、程序集和其他阶段的 SQL 结果。临时产物、缓存、容器及其中的数据库自动回收。

复验制备方交接的本地冻结件时，在上述命令追加 `--batch /绝对路径/frozen-10.5.4` 并使用新的回执目录。入口将固定清单上的维护包映射到本地 `candidates` 和 `carry`，其余依赖来自 nuget.org。

也可将 `ConnectionStrings__Default`、`ConnectionStrings__Second` 分别配置到已有测试实例的两个专用空库，设置本轮唯一的 `DBCONTEXT_SAMPLE_MARKER`，并给 Migrator 和定向入口传入相同环境。用 `dotnet restore aspnet-core/validation/Probe/Probe.csproj -p:R5Sample=true --configfile /绝对路径/回执/NuGet.Config --no-http-cache` 及独立空包缓存还原，再用 `dotnet build aspnet-core/validation/Probe/Probe.csproj -p:R5Sample=true --no-restore -c Release` 生成两入口。分别在 Migrator 和 Probe 的 `bin/Release/net10.0` 输出目录执行 `dotnet MultipleDbContextEfCoreDemo.Migrator.dll -q` 与 `dotnet Probe.dll`，然后在同一对库重跑 Migrator。用独立连接在两个库分别运行 [snapshot.sql](aspnet-core/validation/snapshot.sql)，查询初始、迁移、Probe 退出后和重跑状态，按 Probe 回执对账。

复跑 v10.5.2 首轮公开包时，在独立 Samples 克隆检出 `f228feecfe55b2fa42bb76f5ab318026d8ebe83a`，按该提交的 README 运行原工具。它使用 [v10.5.2 校验附件](https://github.com/dusdong/du.aspnetboilerplate/releases/download/v10.5.2/R5-PACKAGE-CHECKSUMS.json)，SHA-256 为 `be08d2d354d71dcb09802f8161496f213ebdd257826ed5adbf6af77fe9000dd5`。原版对照使用 Samples `128c1ffa785b929fc61f710f8f6f01b25802084c`。该对照的 Course 仓储在工作单元中连到 Default，写入和读回均出现 SQL 208。[原版与首轮公开结果](https://github.com/dusdong/du.aspnetboilerplate/blob/d754f73ae0f7c7d0c69229965afc046d20474274/docs/validation/samples.md#45-r5-公开包双库实测)

## DB-05 核验器离线回归

在普通 Samples 克隆的本目录中，用 Python 3.9+ 和标准库运行以下命令。测试输入是随仓构造的探针事件与两库终态快照，无需 SQL Server、Docker、网络或验收机原件。

```sh
python3 -B aspnet-core/validation/test_db05_verifier.py -v
```

四例逐名报告。有效回执应返回两库各自的提交与回滚结果。其余三例分别删除、重复或改错 Course 的事务内观测，核验器须按预期原因拒绝。四例均符合预期时命令退出 `0`，任一例不符时退出非零。现场事务及独立 SQL 读数按上文的默认 `verify-r5.py --output` 命令复跑。

## DB-07 共享库角色租户隔离

使用上文的 Docker 镜像、SDK、运行时及公开包入口，在本目录运行以下命令。

```sh
python3 -B aspnet-core/validation/verify-r5.py --mode db07 --output /绝对路径/角色隔离验收回执
```

入口先在本轮专用的两个空库运行真实 Migrator，核对迁移历史和种子，再从宿主管理员会话经现有租户服务创建共享 Default 库的租户 B。定向 Probe 使用真实的宿主、默认租户 A 和租户 B 管理员，通过 DI 调用同一个 `IRoleAppService`。角色 Probe 使用样例 Identity 装配和 ABP 事件总线，让租户服务授予权限后按正常机制更新权限缓存。每次角色调用都使用新的作用域和工作单元，并核对 `Pages.Roles`、会话租户、实际数据库和默认 `MayHaveTenant` 过滤状态。

退出 `0` 表示三个身份分别创建自己的角色，在新作用域只读到自己的本轮角色。A、B 分别更新本方角色并从新作用域读回，按已有角色 ID 尝试更新对方角色时，角色管理器分别报告找不到目标。独立 SQL 在创建、本方更新和每次交叉请求后对照 Default 中三行的 ID、`TenantId`、名称和显示名。回执的 `probe.log` 含会话、业务结果和 SQL 逐行结果，`assertions.json` 汇总各阶段，`tenant-roles-final-*.log` 保留最终分库快照。容器和临时缓存自动回收。

本次覆盖共享 Default 库的角色应用服务。Web 登录和独立租户数据库分别验收。DB-05 继续使用上文默认命令。

### DB-07 回执离线回归

在普通 Samples 克隆的本目录中，用 Python 3.9+ 和标准库运行以下命令。测试以随仓构造的 Probe 事件和两库终态快照调用现场验收使用的汇总函数，无需 SQL Server、Docker、网络或验收机原件。

```sh
python3 -B aspnet-core/validation/test_db07_verifier.py -v
```

完整回执应汇总三方角色、列表和更新结果，以及四个阶段的 SQL 读数。两个反例分别删除租户 B 的首次列表观测和 `after-b-to-a` 阶段的 B 角色行。前者应指出租户 B 的 `list`，后者应指出该阶段及缺少的角色 ID 或唯一标记。三例均符合预期时退出 `0`，任一判定或诊断不符时退出非零。现场角色隔离按上文 `verify-r5.py --mode db07 --output` 命令复跑。

### 审计参数回执离线回归

在普通 Samples 克隆的 `MultipleDbContextEfCoreDemo` 目录，用 Python 3.9+ 的标准库执行以下命令。

```sh
python3 -E -S -B aspnet-core/validation/test_audit_parameters.py -v
```

四个 ASCII 用例调用 SQL 实跑使用的参数核验器。完整回执应返回两条归属正确的记录。另三例各自只删除一行、替换超长记录中保留的一个 ASCII 字符，或改动一行的用户 ID，并核对具体拒绝原因。另有两个中文用例重放正式原件并核对等长错文的诊断。六例均通过时命令退出 `0`。[中文 SQL 与归档原件](#中文审计参数的历史列边界) · [历史列的 SQL 复跑](#审计参数在-default-历史列中的存储)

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

### 审计参数在 Default 历史列中的存储

使用上述 SDK、共享运行时、公开源及隔离 SQL Server 镜像，在本目录运行：

```bash
python3 -B aspnet-core/validation/verify-r5.py --mode audit --output /绝对路径/审计参数验收回执
```

入口从独立空缓存还原公开 R5，构建 Probe 和 Migrator 并运行双库迁移。种子 Default 租户管理员在同一个 Castle 代理上调用两次 `EchoAsync`。合成文本中的两个标记各异，实际审计序列化长度分别为 1024 和 1025 个 ASCII 字符。调用方逐次核对全文返回值；作用域结束后，由独立 SQL 连接按本轮标记读取历史列、行 ID、租户、用户、服务、方法、字节数及参数原文。

`audit-before.log` 和 `audit-after.log` 保存两次 SQL 读数；`probe.log` 保存原始输入、返回值和存储类型，`assertions.json` 保留逐行核对结果。满长参数应原样保存，超长参数应为完整原文的前 1021 字符加 `...`，各占 2048 字节。另以未写入的标记查询同一数据库，再将空读数与刚才成功的业务回执交给同一核验命令；`audit-missing-check.log` 应指出对应标记为零行，子进程退出 1。各项验收及隔离对照符合预期时，总命令退出 0 并回收容器和临时缓存。

### 业务提交或回滚后的审计追溯

在本目录使用公开 R5、上述 SDK 与隔离 SQL Server 镜像运行：

```bash
python3 -B aspnet-core/validation/verify-r5.py --mode audit-rollback --output /绝对路径/回滚审计回执
```

入口在专用空库运行 Migrator，以 Default 租户的种子管理员经同一受审计代理方法 `AuditedPersonService.WriteAsync` 分别执行提交和抛错两组，每次调用独占自己的事务工作单元。服务通过普通仓储写入 Person，并用仓储所在连接和当前事务按数据库、ID、标记核对一行。成功调用返回该 ID；失败调用随后抛出带本轮标记的 `ExpectedAuditRollback`，调用方核对原类型与消息。

`probe-commit.log` 和 `probe-rollback.log` 保留会话、事务内读数和调用方结局。每个 Probe 退出后，sqlcmd 用新连接独立查询业务行及审计行。与启动前的 `rollback-sql-before.log` 对照，`rollback-sql-commit.log` 应有一条成功 Person 和一条无异常的成功审计；`rollback-sql-rollback.log` 应保留前两行，本次失败 Person 零行、失败审计一行。核验同时对账参数、用户、租户、服务、方法及异常消息。删除最终回执中失败审计行的副本交给同一核验器，`rollback-missing-check.log` 应报告对应标记为零行，子进程退出 1。真实读数和反例均符合约定时，总命令退出 0。包图、各入口实载摘要、迁移、退出码与容器回收记录位于同一回执目录。

### 回滚审计的唯一调用方终态

在本目录用 Python 标准库执行六个具名用例。核验器在每次调用的日志中合计 `caller-return` 和 `caller-exception`，恰有一个终态时再核对类型、标记及返回 ID 或异常。同一次调用的 `person-in-transaction` 须早于该终态，两条观测之间允许有其他运行记录。六例覆盖完整回执、缺少失败审计、两个方向的终态冲突，以及成功和回滚各自的事件倒序。全部通过时退出 `0`。

```sh
python3 -E -S -B aspnet-core/validation/test_audit_rollback.py -v
```

### 两租户的成功与回滚审计

在本样例目录执行以下命令。需要 Python 3、.NET SDK 10.0.404、Docker 及上述固定摘要的 SQL Server 2022 镜像，且能够下载公开 R5 签后材料和 NuGet 包。

```sh
python3 -B aspnet-core/validation/verify-r5.py --mode tenant-audit --output /绝对路径/双租户审计回执
```

本模式冷还原公开包并以 Release 构建。迁移后，探针经租户服务创建使用共享 Default 库的租户 B，通过 Identity 读取默认租户 A 和新租户 B 的管理员。独立 SQL 同时读取两组实际身份和本轮标记的空基线。随后依次执行 A 成功、B 成功、A 回滚、B 回滚。四次均经 `AuditedPersonService.WriteAsync`，事务内按 ID 和标记读取 Person，调用结束并释放作用域后再从新连接读取业务行和审计行。

每轮输出保留在 `run-*` 下。`assertions.json` 列出每笔调用的会话、事务内读数、唯一终态、最终业务行及审计行。`tenant-audit-sql-*.log` 保留各阶段独立 SQL，`tenant-audit-wrong-owner.log` 是只更换最后一条失败审计租户和用户的副本，诊断在 `tenant-audit-wrong-owner-check.log`，该步骤应退出 1，正式命令应退出 0。复核已有原件时可运行 `python3 -B aspnet-core/validation/verify_tenant_audit.py <run目录> <Default库名> <本轮标记前缀> <最终SQL快照路径>`。本结果用于判断审计行的租户与用户归属，Person 以 ID 和标记对账。

### 中文审计参数的历史列边界

在本样例目录运行 `python3 -B aspnet-core/validation/verify-r5.py --mode audit-zh --output "$PWD/audit-zh-evidence"`。沿用公开 R5、SDK 10.0.404 和固定的 SQL Server 2022 镜像。两笔业务输入含不同标记和“中文”，按实际审计序列化结果填充至 1024、1025 个 UTF-16 单元。核对完整业务返回及独立 SQL 中的身份、参数和字节数。`audit-check.log` 记录两笔全文、保留前缀中的汉字表示和从零起算的 UTF-16 偏移。

同一 SQL 运行的探针日志、前后快照和预期报告保存在 `aspnet-core/validation/audit-zh/`。在本目录运行 `python3 -E -S -B aspnet-core/validation/test_audit_parameters.py -v`，仅用标准库复验四个 ASCII 用例及两个中文用例。中文反例只在超长 SQL 行中将一个“中”换为“文”，保留业务标记、截断后缀及字节数。

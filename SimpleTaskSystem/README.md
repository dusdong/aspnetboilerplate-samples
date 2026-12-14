# Important

Issues of this repository are tracked on https://github.com/aspnetboilerplate/aspnetboilerplate. Please create your issues on https://github.com/aspnetboilerplate/aspnetboilerplate/issues.

# Introduction

This is a template to create **ASP.NET Core MVC / Angular** based startup projects for [ASP.NET Boilerplate](https://aspnetboilerplate.com/Pages/Documents). It has 2 different versions:

1. [ASP.NET Core MVC & jQuery](https://aspnetboilerplate.com/Pages/Documents/Zero/Startup-Template-Core) (server rendered multi-page application).
2. [ASP.NET Core & Angular](https://aspnetboilerplate.com/Pages/Documents/Zero/Startup-Template-Angular) (single page application).
 
User Interface is based on [AdminLTE theme](https://github.com/ColorlibHQ/AdminLTE).
 
# Download

Create & download your project from https://aspnetboilerplate.com/Templates

# Screenshots

#### Sample Dashboard Page
![](_screenshots/module-zero-core-template-ui-home.png)

#### User Creation Modal
![](_screenshots/module-zero-core-template-ui-user-create-modal.png)

#### Login Page

![](_screenshots/module-zero-core-template-ui-login.png)

## Angular 19 维护入口

样例前端使用 Angular `19.2.1`、`abp-ng2-module 12.1.0` 与 `abp-web-resources 6.1.0`。后端默认使用本目录的 .NET 8 Web.Host 与 ASP.NET Boilerplate `9.1.0`，也可[显式选择 R5](#r5-公开包入口)。从 [Angular 工作区](angular/README.md) 按冻结锁还原、启动、构建和运行测试。

本地运行需要独立的 SQL Server 样例库，以及浏览器可访问的 HTTPS 开发证书。先为 Migrator 和 Host 设置相同的 `ConnectionStrings__Default`。在 `aspnet-core/src/SimpleTaskSystem.Migrator` 运行 `dotnet run -- -q` 完成迁移和种子初始化，再在 `aspnet-core/src/SimpleTaskSystem.Web.Host` 运行 `dotnet run`。默认 Host 地址为 `https://localhost:44311`，Angular 地址为 `http://localhost:4200`。若调整地址，同时核对 Host 的 `App:CorsOrigins` 与 Angular 工作区 `src/assets/appconfig*.json`。

使用样例库的种子账号登录后，在侧栏选择 **Tasks**。该页面支持查看全部、进行中和已完成任务，并通过 **Create** 对话框创建和指派任务。

2026-12-01 在 macOS ARM64 上验证了冻结锁还原、生产构建和现有 Karma 用例。在 Chrome for Testing `158.0.8127.88` 中，样例生产前端连接实际 Web.Host 与独立 SQL Server 数据库。实测登录和创建任务均返回 HTTP 200，任务查询携带 Bearer 认证头。进行中、已完成和全部三个筛选分别发出 `State=1`、`State=2`、`State=0`，页面列表与 Host 返回结果一致。

### R5 公开包入口

在 SQL Server 样例库上使用 `R5Sample=true` 可选择 `net10.0`。Host 和 Migrator 沿各自的项目引用链启用同一模式。六个生产项目沿用现有程序集及类型。直接 Du 包使用精确范围 `[10.5.4]`，EF Core SQL Server、Design、Tools 和 JwtBearer 使用精确范围 `[10.0.16]`。前端沿用同一份 Angular 冻结锁和 production 构建。

历史快照按原值核验。离线命令 `reconcile.py` 和 `check_create_handoff.py` 不带版本参数时仍检查归档的 `10.0.15`。当前演练须传 `--ef-version 10.0.16`。已登记的迁移行及迁移源码保持原值，两批的新增行不能互相代用。用 `python3 -B -m unittest discover -s validation -p test_migration.py` 运行离线回归。

在存量运行时的隔离迁移演练中，另设 `R5SampleNet9=true` 选择源端 `net9.0`。源端仍使用同一套公开 Du 包和 R5 数据库迁移 ID，EF Core SQL Server、Design 和 Tools 精确固定为 `[9.0.18]`，JwtBearer 精确固定为 `[9.0.10]`。源端启动需要 .NET 和 ASP.NET Core 9 共享运行时。在 SimpleTaskSystem 目录执行以下命令可单独构建源端的两个入口。普通 R5 和验收工具的默认调用沿用 .NET 10。

```bash
work=$(mktemp -d)
bash validation/build.sh "$work/source" r5-net9
```

输出位于 `"$work/source"` 下的 `r5-net9-Migrator` 和 `r5-net9-Web.Host` 目录。

#### R5 同库接续与独立恢复

2026-12-07 自维护演练以 `net9.0` 公开 R5 为已部署源端，目标为 `net10.0` 公开 R5。为复跑新建本轮专用 SQL Server 实例、环回端口和库名，使用随机凭据和同一业务键。

1. 用 .NET 9 Migrator 初始化专用源库。以 `Default` 租户中获 `Pages.Users` 的管理员，在 .NET 9 Host 调用 `POST /api/services/app/User/Create`。用带 Bearer 的 `GET /api/services/app/User/GetAll?Keyword=<业务键>&SkipCount=0&MaxResultCount=10` 和独立 SQL 核对同一用户。
2. 对源库生成 `COPY_ONLY, CHECKSUM` 备份，从核过 SHA-256 的留存字节恢复到新的候选库。候选库上的两份 .NET 9 入口确认库身份、迁移 ID 和同一授权请求，再保存升级前恢复点。
3. 在同一候选库运行 .NET 10 Migrator。通过 .NET 10 Host 新会话读回同一键，再用真实 User 服务创建一个不同的合成键。对账业务、登录及审计写入，保存升级后备份。
4. 分别将两份恢复点恢复到独立库，用相应版本 Host 查询两键并与 SQL 对账。登录验证前后分别记录数据库身份、用户、登录和审计，可区分备份带入的记录与验证过程中产生的记录。

本次两代同库保留相同的 29 条迁移。源端和目标端均读回初始用户，目标新增用户仅由升级后恢复点带入。主仓提供固定输入补丁、双入口部署和备份恢复命令，以及可用普通克隆核对的脱敏回执。[实操复跑与证据](https://github.com/dusdong/du.aspnetboilerplate/blob/main/docs/maintenance/r5-site-runtime-replay.md)

#### 公共构建参数与既有样例验收

安装 .NET SDK `10.0.404`。先在新建的复跑目录执行以下命令，将 SDK 固定在该目录及其子目录，避免同机更新的 SDK 被自动选中。

```bash
dotnet new globaljson --sdk-version 10.0.404 --roll-forward disable
```

在这个复跑目录下为 Migrator 和 Web.Host 各准备一个独立源码副本，分别从各自的 `aspnet-core` 目录执行下面的 Bash 命令。为每次还原选择全新的缓存目录。原版复跑也用独立的两个副本，选择 `SAMPLE_MODE=original`，使用 .NET 和 ASP.NET Core 8 共享运行时。本轮原版用 `8.0.22`，可从 Samples 提交 `841814285e6a3663520d0b7fd1576ce2eb73c3c0` 取得固定历史源码。

在源码目录之外准备 `NuGet.Config`，内容如下。

```xml
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
  <fallbackPackageFolders><clear /></fallbackPackageFolders>
</configuration>
```

```bash
set -e
entry=SimpleTaskSystem.Migrator   # Host 副本填写 SimpleTaskSystem.Web.Host
sample_mode=${SAMPLE_MODE:-r5}
nuget_config="/绝对路径/NuGet.Config"
cache="$(mktemp -d "${TMPDIR:-/tmp}/sts-nuget.XXXXXXXX")"
export NUGET_PACKAGES="$cache/packages"
export NUGET_HTTP_CACHE_PATH="$cache/http"
export NUGET_PLUGINS_CACHE_PATH="$cache/plugins"
export NUGET_SCRATCH="$cache/scratch"
unset R5Sample R5SampleNet9
set --
case "$sample_mode" in
  original) tfm=net8.0 ;;
  r5) set -- -p:R5Sample=true; tfm=net10.0 ;;
  r5-net9) set -- -p:R5Sample=true -p:R5SampleNet9=true; tfm=net9.0 ;;
  *) printf '未知构建模式：%s\n' "$sample_mode" >&2; exit 2 ;;
esac
test "$(dotnet --version)" = 10.0.404
project="src/$entry/$entry.csproj"
dotnet restore "$project" "$@" --configfile "$nuget_config" --no-http-cache
dotnet build "$project" "$@" -c Release --no-restore
cd "src/$entry/bin/Release/$tfm"
```

把 `ConnectionStrings__Default` 通过私有运行环境指向该场景的同一专用 SQL Server 库。在 Migrator 的 Release 输出目录运行 `dotnet SimpleTaskSystem.Migrator.dll -q`，确认退出 `0` 并读回迁移历史。在 Host 的 Release 输出目录运行 `dotnet SimpleTaskSystem.Web.Host.dll`。样例的 `Kestrel:Endpoints:Http:Url` 默认绑定 `https://localhost:44311`。需要隔离端口时，设置 `Kestrel__Endpoints__Http__Url` 和 `App__ServerRootAddress` 为实际 HTTPS 地址。Kestrel 已配置的端点优先于 `ASPNETCORE_URLS`。确保浏览器信任 Host 的 HTTPS 证书，`App__CorsOrigins` 和 `App__ClientRootAddress` 指向实际前端。

在独立 Angular 副本用 Node `22.22.0`、Yarn `1.22.22` 按[冻结锁](angular/README.md)安装并运行 `yarn build`。复用同次构建的 `dist/` 静态资产，在各场景的静态副本中配置 `assets/appconfig.production.json` 的前端与 Host 地址和续期开关。页面路由回退到 `index.html`。可核对浏览器实收主脚本和全局脚本的 SHA-256 是否与该次构建相同。

1. **独立空库。** 迁移前确认库内无用户表。首次 R5 迁移应登记 29 条 `10.0.16` 记录，包含 `20261203100303_R5SqlServerModelAlignment`，并初始化种子和任务权限。关闭两端续期开关，登录后创建并指派任务、更新为已完成，检查全部、进行中和已完成筛选对应 `State=0/1/2`，对账任务 API、页面与 SQL。任务请求使用 Bearer，默认登录无 Identity 会话票据或续期请求。
2. **原版同库接续。** 先由原版迁移及 Host 在另一专用库生成 28 条 `8.0.1` 历史和一条已完成任务。停写后记录数据库身份、迁移、账号和任务，做含校验和的完整备份，运行 `RESTORE VERIFYONLY ... WITH CHECKSUM` 核对介质并记录备份集与 SHA-256。对同一原库运行 R5 Migrator，确认原 28 条历史与原任务仍在，只追加 1 条 `10.0.16` 迁移。该迁移为登录尝试添加可空的 `FailReason`，并将审计列 `Parameters` 扩为 `nvarchar(max)`，模型上限为 4096。用新浏览器会话和原账号读回原任务，再新建一条带唯一标记的任务，记录它在升级后写入。
3. **可选 Identity 续期。** 按[登录与续期](#登录与续期)在同站点 HTTPS 的两端开启功能，开新浏览器会话，以独立样例库和 12 秒时效等待访问令牌实际到期。切换一次任务筛选，确认原查询 401、单次续期 200/成功、同查询带新 Bearer 重试 200，并读回同账号任务、观察原订阅完成。检查票据保护和正常退出 204，退出后续期应返回 401。
4. **恢复原版。** 读取备份逻辑文件名，将升级前备份用独立库名和两份独立 MDF/LDF 路径执行 `RESTORE DATABASE ... WITH MOVE ..., CHECKSUM, RECOVERY`。先核对库身份、原 28 条迁移、账号及原任务，确认无升级后标记。让原版 Host 指向恢复库，在新浏览器会话用原账号登录、读回原任务，再核对该次成功登录记录与仍为一条的任务数。保留升级库及写入清单，按业务记录对账和补录恢复点后的新增与变更。

现有 `SimpleTaskSystem.Tests` 使用原版入口，默认项目引用属性即可运行。nuget.org 当前缺 `Du.Abp.TestBase 10.5.4` 与 `Du.Abp.AspNetCore.TestBase 10.5.4`，R5 测试套件未执行。历史 `SimpleTaskSystem.Web.Tests` 位于解决方案之外，定向构建因缺失 `SimpleTaskSystem.Web.Mvc` 失败，未执行用例。

### 恢复点后的任务补录与升级审计参数

在 SimpleTaskSystem 目录运行下列命令。需要 Python 3.10+、Bash、Docker（可运行 Linux AMD64 SQL Server 2022）、.NET SDK 10.0.404 以及 .NET / ASP.NET Core 8 和 10 的共享运行时。若原版 8 的运行时单独安装，将 `STS_DOTNET8` 设为其 `dotnet` 可执行文件的绝对路径。构建目录与两个回执目录均使用新路径。

```bash
work=$(mktemp -d)
bash validation/build.sh "$work/release"
python3 -B validation/restore.py "$work/release" "$work/restore"
python3 -B validation/audit.py "$work/release" "$work/audit"
```

构建从 nuget.org 选择原版 ABP 9.1.0、公开 R5 10.5.4，分别生成 Host 和 Migrator。B 额外构建带 `ObserveTaskAudit=true` 的 R5 Host。它只记录本次标记匹配的创建调用，随即调用原审计存储，记录位置由验收入口传入。每轮使用独立 SQL 容器、库、标记和环回端口。完成后 Host 停止、容器及其卷回收。输出目录保留脱敏 HTTP、完整 SQL 读数、实际入口及包摘要。备份文件在 A 的专用卷内，回执保留备份集、SHA-256 和校验结果。

**A 的只读清单。** `backup.json` 是停写备份时的读数，`source.json` 是升级后停写快照。首次清单应恰有一笔更新和一笔创建。采集器核对库身份、迁移、标记、备份任务 ID 和指派账号后，才向恢复库原版 Host 补录。两个真实 ID 分别按标记从 SQL 读回，创建时间和两库登录另列。下列命令可仅用回执重算清单。

```bash
a="$work/restore"
python3 -B validation/reconcile.py --ef-version 10.0.16 "$a/backup.json" "$a/source.json" "$a/before.json"
python3 -B validation/reconcile.py --ef-version 10.0.16 "$a/backup.json" "$a/source-final.json" "$a/after.json"
```

**B 的现场与重放。** 离线重放默认核对 EF Core 10.0.15 历史归档，当前采集按下例显式指定 10.0.16。 `legacy-audit.json` 和 `retained-audit.json` 保存迁移前后的短任务审计原行。另一次短请求用于测量序列化开销。两笔正式创建分别使用不同标记，业务结果见 `http.json`、`final.json`，持久化前原文见 `server.jsonl`，独立 SQL 全文和字节数见 `audit-rows.json`。正常命令应报告两笔并退出 0。指定等长错文副本时，应指出超长记录标记和“审计全文差异”并退出 1。

```bash
b="$work/audit"
python3 -B validation/audit_replay.py --ef-version 10.0.16 "$b"
python3 -B validation/audit_replay.py --ef-version 10.0.16 "$b" --sql "$b/wrong-text.json"
```

### 升级审计的查询回执与中断补录

从主仓普通克隆核对已初始化的 Samples 后，可用标准库重放归档的 14 份原件。命令先校验 SHA-256，再验证正常两笔、四个查询字段错误、提前读回和 SQL 等长错文。每例记录真实退出码、诊断及耗时。副本位于临时目录。

```bash
test "$(git rev-parse HEAD:aspnetboilerplate-samples)" = "$(git -C aspnetboilerplate-samples rev-parse HEAD)" || exit 1
python3 -E -S -B aspnetboilerplate-samples/SimpleTaskSystem/validation/check_query_receipts.py \
  docs/validation/simpletasksystem-upgraded-audit
```

成功回执中 `verifiedFiles` 为 14，`cases` 按实际完成的重放记录。入口核对归档两笔、错误数据库、HTTP 500、错误方法、错误筛选、提前读回、SQL 等长错文各出现一次。归档两笔退出 0，六个反例各退出 1 且诊断符合预期时，总入口退出 0。若漏跑或重复替代，总入口非零退出并列出缺失、重复或清单外的名称。

在 SimpleTaskSystem 目录使用前节的构建目录运行分段演练，输出目录须为新路径。第一段在更新提交后记录独立 SQL 并结束 Host。第二段重启原版 Host，用同一账号重新登录、重新读取两个库，按中间清单创建唯一剩余任务。补录后的新会话再读两笔任务。省略开关仍运行连续补录。

```bash
b="$work/interrupted"
python3 -B validation/restore.py "$work/release" "$b" --interrupt-after-update
python3 -B validation/reconcile.py --ef-version 10.0.16 "$b/backup.json" "$b/source.json" "$b/before.json"
python3 -B validation/reconcile.py --ef-version 10.0.16 "$b/backup.json" "$b/source-resumed.json" "$b/target-resumed.json"
python3 -B validation/reconcile.py --ef-version 10.0.16 "$b/backup.json" "$b/source-final.json" "$b/after.json"
```

三个输出分别对应 `plan-before.json`、`plan-resumed.json`、`plan-after.json`。按顺序核对待办数 2、1、0，`handoff.json` 中应有来自两个 Host 进程的一次 PUT 200 和一次 POST 200。

#### 恢复文件核验与不同任务 ID

从已初始化 Samples 的主仓根目录运行下列命令。入口先校验原件 SHA-256，再逐项比对三份清单，并在临时副本验证空清单、缺文件、逻辑名或类型不符、缺路径和跨库路径重合。每份错误输入都须由正式对账入口退出 1，标准输出为空。

```bash
test "$(git rev-parse HEAD:aspnetboilerplate-samples)" = "$(git -C aspnetboilerplate-samples rev-parse HEAD)" || exit 1
python3 -E -S -B aspnetboilerplate-samples/SimpleTaskSystem/validation/check_restore_files.py \
  docs/validation/simpletasksystem-interrupted-restore
```

从 SimpleTaskSystem 目录在新工作目录运行以下 SQL Server 2022 演练。脚本从本轮备份恢复出独立数据库，对上库名、GUID、逻辑文件和物理路径后，仅推进该库的 AppTasks 自增计数。`id-gap.json` 保存准备前后的计数及任务行。`task-ids.json` 按标记记录旧任务的备份 ID 和两笔任务在两库实际取得的 ID。最终登录的 GetTasks 和独立 SQL 须分别对上恢复侧两个 ID。

```bash
work=$(mktemp -d)
bash validation/build.sh "$work/release"
python3 -B validation/restore.py "$work/release" "$work/different-ids" --interrupt-after-update --different-task-ids
```

#### 创建已提交后重启接续

从已初始化 Samples 的主仓根目录运行离线分支对照。终态输入应得到零待办、零任务写调用，中间输入应只调用一次创建。

```bash
python3 -E -S -B aspnetboilerplate-samples/SimpleTaskSystem/validation/check_create_handoff.py branch \
  docs/validation/simpletasksystem-restored-task-ids/sql
```

从 SimpleTaskSystem 目录运行三段原版 Host 演练。第二段收到创建响应后，取证方用独立 SQL 见证新行，随后扣留确认并结束 Host。第三段重新登录、读取两库、重算清单，再查询任务。发送前的尝试保存在 `task-attempts.json`，响应保存在 `http.json`。此场景模拟单操作者在确认前中断。

```bash
work=$(mktemp -d)
bash validation/build.sh "$work/release"
python3 -B validation/restore.py "$work/release" "$work/created" --interrupt-after-update --interrupt-after-create
python3 -E -S -B validation/check_create_handoff.py receipt --ef-version 10.0.16 "$work/created"
```

### 登录与续期

`AppAuthService` 调用 `POST /api/TokenAuth/Authenticate`，保存访问令牌和用于 SignalR 的加密访问令牌。应用从根模块注册 `AbpHttpInterceptor`，任务代理通过 Angular `HttpClient` 发出请求，由拦截器从令牌存储补入 Bearer。Host 使用 `JwtBearer` 验证访问令牌，样例配置的有效期为一天。

缺省模式继续使用有效期一天的访问令牌登录。需要从样例自身的 Identity 会话续期时，使用同站点 HTTPS 前端和 Host。开发机可使用 `https://localhost:4200` 和 `https://localhost:44311` 两个入口。

1. 在 Web.Host 设置 `Authentication__IdentitySession__IsEnabled=true`。把前端的完整 HTTPS 来源加入 `App__CorsOrigins`，并设置 `App__ClientRootAddress` 为前端 HTTPS 地址。
2. 在 [Angular 运行时配置](angular/README.md#启用-identity-会话续期) 启用 `identitySessionRefreshEnabled`，并核对前端及 Host 地址。
3. 在浏览器登录并进入 **Tasks**。已启用模式的访问令牌默认 15 分钟。在独立样例库里复验时，可将 `Authentication__IdentitySession__AccessTokenLifetimeSeconds` 设置为 12，等待实际到期后切换任务筛选。浏览器应依次收到任务查询 401、续期 200、同一查询 200。

Identity 会话采用限定认证路径的 HttpOnly、Secure、SameSite=Strict cookie。续期和退出由服务端核对 HTTPS、配置的来源、会话请求标记和租户。续期重新检查账号、租户与安全戳，并更新 JWT 和 SignalR 凭据。普通会话默认最多 8 小时。选中 **Remember me** 时，cookie 最多保留 7 天。可通过 `Authentication__IdentitySession__LifetimeSeconds`、`Authentication__IdentitySession__RememberedLifetimeSeconds` 调整绝对期限。样例票据保存在当前 Host 进程的内存中。退出使对应票据失效，已经签发的 Bearer 按自身有效期处理。

业务 HTTP 接口继续要求 Bearer。两端将开关关回默认值即可恢复只用访问令牌。短时配置用于隔离验收。2026-12-01 已用公开锁和封存双包在实际 SQL Server 样例库验证正常登录、到期续期、同账号任务与退出。

# Documentation

* [ASP.NET Core MVC & jQuery version.](https://aspnetboilerplate.com/Pages/Documents/Zero/Startup-Template-Core)
* [ASP.NET Core & Angular  version.](https://aspnetboilerplate.com/Pages/Documents/Zero/Startup-Template-Angular)

# License

[MIT](LICENSE).

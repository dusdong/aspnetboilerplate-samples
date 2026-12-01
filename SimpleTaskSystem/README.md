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

样例前端使用 Angular `19.2.1`、`abp-ng2-module 12.1.0` 与 `abp-web-resources 6.1.0`。后端使用本目录的 .NET 8 Web.Host 与 ASP.NET Boilerplate `9.1.0`。从 [Angular 工作区](angular/README.md) 按冻结锁还原、启动、构建和运行测试。

本地运行需要独立的 SQL Server 样例库，以及浏览器可访问的 HTTPS 开发证书。先为 Migrator 和 Host 设置相同的 `ConnectionStrings__Default`。在 `aspnet-core/src/SimpleTaskSystem.Migrator` 运行 `dotnet run -- -q` 完成迁移和种子初始化，再在 `aspnet-core/src/SimpleTaskSystem.Web.Host` 运行 `dotnet run`。默认 Host 地址为 `https://localhost:44311`，Angular 地址为 `http://localhost:4200`。若调整地址，同时核对 Host 的 `App:CorsOrigins` 与 Angular 工作区 `src/assets/appconfig*.json`。

使用样例库的种子账号登录后，在侧栏选择 **Tasks**。该页面支持查看全部、进行中和已完成任务，并通过 **Create** 对话框创建和指派任务。

2026-12-01 在 macOS ARM64 上验证了冻结锁还原、生产构建和现有 Karma 用例。在 Chrome for Testing `158.0.8127.88` 中，样例生产前端连接实际 Web.Host 与独立 SQL Server 数据库。实测登录和创建任务均返回 HTTP 200，任务查询携带 Bearer 认证头。进行中、已完成和全部三个筛选分别发出 `State=1`、`State=2`、`State=0`，页面列表与 Host 返回结果一致。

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

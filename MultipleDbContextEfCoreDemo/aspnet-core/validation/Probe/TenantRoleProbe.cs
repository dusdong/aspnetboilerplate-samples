using Abp;
using Abp.Authorization;
using Abp.Authorization.Roles;
using Abp.Authorization.Users;
using Abp.Dependency;
using Abp.Domain.Repositories;
using Abp.Domain.Uow;
using Abp.EntityFrameworkCore;
using Abp.MultiTenancy;
using Abp.Runtime.Session;
using Castle.MicroKernel.Lifestyle;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Storage;
using MultipleDbContextEfCoreDemo.Authorization;
using MultipleDbContextEfCoreDemo.Authorization.Roles;
using MultipleDbContextEfCoreDemo.Authorization.Users;
using MultipleDbContextEfCoreDemo.EntityFrameworkCore;
using MultipleDbContextEfCoreDemo.MultiTenancy;
using MultipleDbContextEfCoreDemo.MultiTenancy.Dto;
using MultipleDbContextEfCoreDemo.Roles;
using MultipleDbContextEfCoreDemo.Roles.Dto;
using System.Data;
using System.Transactions;
using static Program;

internal sealed class TenantRoleProbe(IIocManager ioc, string connectionString, string database, string marker)
{
    private sealed record Administrator(string Side, int? TenantId, long UserId);
    private sealed record RoleRow(int Id, int? TenantId, string Name, string DisplayName);

    public static Task Run(IIocManager ioc, string connectionString, string database, string marker) =>
        new TenantRoleProbe(ioc, connectionString, database, marker).Run();

    private async Task Run()
    {
        Check((marker + "-host").Length <= AbpRoleBase.MaxNameLength, "DB-07 本轮标记超出样例角色名称长度限制。");
        var administrators = await PrepareAdministrators("db07");
        var roles = new RoleDto[administrators.Length];
        for (var i = 0; i < administrators.Length; i++)
        {
            var admin = administrators[i];
            var name = marker + "-" + admin.Side;
            var role = await WithRoles(admin, "create", service => service.CreateAsync(
                new CreateRoleDto { Name = name, DisplayName = name }));
            Check(role.Id > 0 && role.Name == name && role.DisplayName == name, $"{admin.Side} 返回的角色 ID、标记或显示名不同。");
            roles[i] = role;
            Emit("db07-created", new { admin.Side, admin.TenantId, role.Id, role.Name, role.DisplayName });
        }
        Check(roles.Select(role => role.Id).Distinct().Count() == 3, "三个角色应有不同的 ID。");
        await VerifySql("created", administrators, roles);
        for (var i = 0; i < administrators.Length; i++)
        {
            await VerifyVisible("list", administrators[i], roles[i]);
        }

        for (var i = 1; i < administrators.Length; i++)
        {
            var admin = administrators[i];
            var role = roles[i];
            var displayName = role.Name + "-updated";
            var updated = await WithRoles(admin, "update-own", service => service.UpdateAsync(WithDisplayName(role, displayName)));
            Check((updated.Id, updated.Name, updated.DisplayName) == (role.Id, role.Name, displayName),
                $"{admin.Side} 更新返回的角色不同。");
            roles[i] = updated;
            Emit("db07-own-updated", new { admin.Side, updated.Id, updated.Name, updated.DisplayName });
            await VerifyVisible("read-own", admin, updated);
        }
        var baseline = await VerifySql("own-updated", administrators, roles);

        await VerifyInvisibleUpdate(administrators[1], roles[2]);
        await VerifySql("after-a-to-b", administrators, roles, baseline);
        await VerifyInvisibleUpdate(administrators[2], roles[1]);
        await VerifySql("after-b-to-a", administrators, roles, baseline);
        Emit("db07-complete", new { database, marker, scenarios = 4 });
    }

    internal async Task PrepareAuditTenants()
    {
        var administrators = await PrepareAdministrators("tenant-audit");
        Emit("tenant-audit-administrators", administrators.Where(admin => admin.TenantId.HasValue));
    }

    private async Task<Administrator[]> PrepareAdministrators(string scenario)
    {
        var tenantA = await InScope(null, null, async () =>
        {
            using var tenants = ioc.ResolveAsDisposable<IRepository<Tenant>>();
            var tenant = await tenants.Object.SingleAsync(t => t.TenancyName == AbpTenantBase.DefaultTenantName);
            Check(tenant.IsActive && string.IsNullOrEmpty(tenant.ConnectionString), "默认租户 A 必须使用共享库。");
            return tenant.Id;
        });
        var host = await FindAdministrator("host", null);
        var tenantName = scenario + "-" + Guid.NewGuid().ToString("N");
        var tenantB = await InScope(host.TenantId, host.UserId, async () =>
        {
            await CheckPermission(PermissionNames.Pages_Tenants);
            using var tenants = ioc.ResolveAsDisposable<ITenantAppService>();
            return await tenants.Object.CreateAsync(new CreateTenantDto
            {
                TenancyName = tenantName,
                Name = tenantName,
                AdminEmailAddress = $"{scenario}-admin@example.invalid",
                IsActive = true
            });
        });
        Check(tenantB.Id > 0 && tenantB.Id != tenantA && tenantB.TenancyName == tenantName && tenantB.IsActive,
            "通过租户服务创建共享库租户 B 失败。");
        Emit(scenario + "-tenant-created", new { tenantId = tenantB.Id, tenantB.TenancyName });

        var administrators = new[] { host, await FindAdministrator("a", tenantA), await FindAdministrator("b", tenantB.Id) };
        Check(administrators.Select(admin => admin.UserId).Distinct().Count() == 3, "三个管理员应有不同的用户 ID。");
        return administrators;
    }

    private async Task<Administrator> FindAdministrator(string side, int? tenantId) =>
        await InScope(tenantId, null, async () =>
        {
            using var users = ioc.ResolveAsDisposable<UserManager>();
            var user = await users.Object.FindByNameAsync(AbpUserBase.AdminUserName);
            Check(user != null && user.IsActive && user.TenantId == tenantId, $"{side} 的管理员不存在或归属不符。");
            var adminRole = tenantId.HasValue ? StaticRoleNames.Tenants.Admin : StaticRoleNames.Host.Admin;
            Check(await users.Object.IsInRoleAsync(user!, adminRole), $"{side} 的用户缺少样例管理员角色。");
            return new Administrator(side, tenantId, user!.Id);
        });

    private async Task<T> InScope<T>(int? tenantId, long? userId, Func<Task<T>> execute)
    {
        using var scope = ioc.IocContainer.BeginScope();
        using var session = ioc.ResolveAsDisposable<IAbpSession>();
        using var identity = session.Object.Use(tenantId, userId);
        using var manager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
        using var unit = manager.Object.Begin(TransactionScopeOption.RequiresNew);
        Check(session.Object.TenantId == tenantId && session.Object.UserId == userId &&
              manager.Object.Current.GetTenantId() == tenantId &&
              manager.Object.Current.IsFilterEnabled(AbpDataFilters.MayHaveTenant),
            "会话、工作单元租户或默认 MayHaveTenant 过滤状态不同。");
        var result = await execute();
        await unit.CompleteAsync();
        return result;
    }

    private async Task CheckPermission(string permission)
    {
        using var checker = ioc.ResolveAsDisposable<IPermissionChecker>();
        Check(checker.Object is MultipleDbContextEfCoreDemo.Authorization.PermissionChecker,
            "探针没有解析到样例 Identity 权限检查器。");
        Check(await checker.Object.IsGrantedAsync(permission), $"当前管理员缺少 {permission}。");
    }

    private Task<T> WithRoles<T>(Administrator admin, string operation, Func<IRoleAppService, Task<T>> execute) =>
        InScope(admin.TenantId, admin.UserId, async () =>
        {
            using var manager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
            using var contextProvider = ioc.ResolveAsDisposable<IDbContextProvider<MultipleDbContextEfCoreDemoDbContext>>();
            var context = await contextProvider.Object.GetDbContextAsync();
            var transaction = context.Database.CurrentTransaction?.GetDbTransaction()
                ?? throw new InvalidOperationException("角色工作单元缺少数据库事务。");
            var actualDatabase = QueryDatabase(context.Database.GetDbConnection(), transaction);
            Check(actualDatabase == database && context.IsMayHaveTenantFilterEnabled, "角色上下文的库或过滤状态不同。");
            await CheckPermission(PermissionNames.Pages_Roles);
            using var service = ioc.ResolveAsDisposable<IRoleAppService>();
            Emit("db07-session", new
            {
                admin.Side, admin.TenantId, admin.UserId, operation, database = actualDatabase,
                unitTenantId = manager.Object.Current.GetTenantId(), mayHaveTenant = context.IsMayHaveTenantFilterEnabled,
                permission = PermissionNames.Pages_Roles, granted = true, service = service.Object.GetType().FullName
            });
            return await execute(service.Object);
        });

    private async Task VerifyVisible(string operation, Administrator admin, RoleDto role)
    {
        var list = await WithRoles(admin, operation, service => service.GetRolesAsync(new GetRolesInput()));
        var visible = list.Items.Where(item => item.Name.StartsWith(marker + "-", StringComparison.Ordinal))
            .Select(item => new { item.Id, item.Name, item.DisplayName }).ToArray();
        Emit("db07-visible", new { admin.Side, operation, visible });
        Check(visible.Length == 1 && (visible[0].Id, visible[0].Name, visible[0].DisplayName) ==
              (role.Id, role.Name, role.DisplayName), $"{admin.Side} 的本轮角色可见集合不同。");
    }

    private async Task VerifyInvisibleUpdate(Administrator admin, RoleDto target)
    {
        try
        {
            await WithRoles<RoleDto>(admin, "update-other", async service =>
            {
                await service.UpdateAsync(WithDisplayName(target, target.Name + "-cross-edit"));
                throw new InvalidOperationException($"{admin.Side} 成功更新了另一租户的角色 {target.Id}。");
            });
        }
        catch (AbpException error) when (error.GetType() == typeof(AbpException) &&
            error.Message == $"There is no role with id: {target.Id}" &&
            error.StackTrace?.Contains("Abp.Authorization.Roles.AbpRoleManager`2.GetRoleByIdAsync", StringComparison.Ordinal) == true &&
            error.StackTrace.Contains("MultipleDbContextEfCoreDemo.Roles.RoleAppService.UpdateAsync", StringComparison.Ordinal))
        {
            Emit("db07-target-invisible", new { admin.Side, admin.TenantId, target.Id, target.Name, error = error.ToString() });
        }
    }

    private async Task<RoleRow[]> VerifySql(string phase, Administrator[] administrators, RoleDto[] roles,
        RoleRow[]? baseline = null)
    {
        // 在业务工作单元释放后，用独立物理连接同时按角色 ID 和本轮名称范围对账。
        var settings = new SqlConnectionStringBuilder(connectionString) { Enlist = false, Pooling = false };
        await using var connection = new SqlConnection(settings.ConnectionString);
        await connection.OpenAsync();
        var actualDatabase = QueryDatabase(connection);
        await using var command = connection.CreateCommand();
        command.CommandText = """
            SELECT Id, TenantId, Name, DisplayName
            FROM dbo.AbpRoles
            WHERE Id IN (@host, @tenantA, @tenantB) OR LEFT(Name, LEN(@prefix)) = @prefix
            ORDER BY Id
            """;
        command.Parameters.Add("@host", SqlDbType.Int).Value = roles[0].Id;
        command.Parameters.Add("@tenantA", SqlDbType.Int).Value = roles[1].Id;
        command.Parameters.Add("@tenantB", SqlDbType.Int).Value = roles[2].Id;
        command.Parameters.Add("@prefix", SqlDbType.NVarChar, 64).Value = marker + "-";
        await using var reader = await command.ExecuteReaderAsync();
        var rows = new List<RoleRow>();
        while (await reader.ReadAsync())
        {
            rows.Add(new RoleRow(reader.GetInt32(0), reader.IsDBNull(1) ? null : reader.GetInt32(1),
                reader.GetString(2), reader.GetString(3)));
        }

        Emit("db07-sql", new { phase, database = actualDatabase, rows });
        var expected = roles.Zip(administrators, (role, admin) =>
            new RoleRow(role.Id, admin.TenantId, role.Name, role.DisplayName)).OrderBy(role => role.Id);
        Check(actualDatabase == database && rows.SequenceEqual(expected), $"{phase} 的 SQL 库或三条角色记录不同。");
        Check(baseline is null || rows.SequenceEqual(baseline), $"{phase} 的 SQL 读数不同于本方更新后的基准。");
        return rows.ToArray();
    }

    private static RoleDto WithDisplayName(RoleDto role, string displayName) =>
        new()
        {
            Id = role.Id,
            Name = role.Name,
            DisplayName = displayName,
            NormalizedName = role.NormalizedName,
            Description = role.Description,
            GrantedPermissions = role.GrantedPermissions
        };
}

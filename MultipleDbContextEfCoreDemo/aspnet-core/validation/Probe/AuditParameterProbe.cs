using Abp.Application.Services;
using Abp.Auditing;
using Abp.Dependency;
using Abp.Runtime.Session;
using Castle.DynamicProxy;
using Castle.MicroKernel.Lifestyle;
using Castle.MicroKernel.Registration;
using Microsoft.Data.SqlClient;
using static Program;

public interface IAuditParameterService : IApplicationService
{
    Task<string> EchoAsync(string value);
}

[Audited]
public class AuditParameterService : IAuditParameterService
{
    public Task<string> EchoAsync(string value) => Task.FromResult(value);
}

internal static class AuditParameterProbe
{
    public static async Task Run(IIocManager ioc, string connectionString, string database, string marker, bool chinese)
    {
        var (tenantId, userId) = await ReadSeedAdministrator(connectionString, database);
        ioc.IocContainer.Register(Component.For<IAuditParameterService>().ImplementedBy<AuditParameterService>());
        using var scope = ioc.IocContainer.BeginScope();
        using var session = ioc.ResolveAsDisposable<IAbpSession>();
        using var identity = session.Object.Use(tenantId, userId);
        using var service = ioc.ResolveAsDisposable<IAuditParameterService>();
        using var storage = ioc.ResolveAsDisposable<IAuditingStore>();
        using var serializer = ioc.ResolveAsDisposable<IAuditSerializer>();
        Check(service.Object is IProxyTargetAccessor, "审计服务必须从 Castle 代理调用。");
        var storeType = ProxyUtil.GetUnproxiedType(storage.Object);
        Check(storeType == typeof(AuditingStore), $"未解析到仓储型审计存储，实得 {storeType.FullName}。");
        Emit("audit-session", new { database, tenantId, userId, store = storeType.FullName,
            service = typeof(AuditParameterService).FullName, method = nameof(IAuditParameterService.EchoAsync) });

        string Serialize(string value) => serializer.Object.Serialize(new Dictionary<string, object> { ["value"] = value });
        foreach (var length in new[] { 1024, 1025 })
        {
            var tag = $"{marker}-{length}";
            var prefix = chinese ? tag + "中文" : tag;
            var value = prefix + new string('x', length - Serialize(prefix).Length);
            var serialized = Serialize(value);
            Check(serialized.Length == length && (chinese || serialized.All(char.IsAscii)), $"序列化结果未达到指定的 {length} 个 UTF-16 单元或字符集不符。");
            Emit("audit-input", new { tag, serialized, length });
            var result = await service.Object.EchoAsync(value);
            Check(result == value, $"{tag} 业务返回值不符。");
            Emit("audit-result", new { tag, result });
        }
    }

    internal static async Task<(int TenantId, long UserId)> ReadSeedAdministrator(string connectionString, string database)
    {
        using var connection = new SqlConnection(connectionString);
        await connection.OpenAsync();
        using var command = connection.CreateCommand();
        command.CommandText = """
            SELECT DB_NAME(), t.Id, u.Id
            FROM dbo.AbpTenants t JOIN dbo.AbpUsers u ON u.TenantId = t.Id
            WHERE t.TenancyName = N'Default' AND u.UserName = N'admin'
              AND t.IsActive = 1 AND u.IsActive = 1 AND t.IsDeleted = 0 AND u.IsDeleted = 0
            """;
        using var rows = await command.ExecuteReaderAsync();
        Check(await rows.ReadAsync() && rows.GetString(0) == database, "Default 库缺少种子租户管理员。");
        var tenantId = rows.GetInt32(1);
        var userId = rows.GetInt64(2);
        Check(!await rows.ReadAsync(), "Default 租户管理员不唯一。");
        return (tenantId, userId);
    }
}

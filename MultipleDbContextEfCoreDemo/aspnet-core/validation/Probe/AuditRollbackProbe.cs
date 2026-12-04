using Abp.Application.Services;
using Abp.Auditing;
using Abp.Dependency;
using Abp.Domain.Repositories;
using Abp.Domain.Uow;
using Abp.Runtime.Session;
using Castle.DynamicProxy;
using Castle.MicroKernel.Lifestyle;
using Castle.MicroKernel.Registration;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Storage;
using MultipleDbContextEfCoreDemo.Persons;
using static Program;

public interface IAuditedPersonService : IApplicationService
{
    Task<int> WriteAsync(string marker, bool fail);
}

public sealed class ExpectedAuditRollback(string marker) : Exception(marker);

[Audited]
public class AuditedPersonService(IRepository<Person> repository, IUnitOfWorkManager units) : IAuditedPersonService
{
    [UnitOfWork(isTransactional: true)]
    public async Task<int> WriteAsync(string marker, bool fail)
    {
        var id = await repository.InsertAndGetIdAsync(new Person { Name = marker });
        var context = await GetRepositoryWithDbContext(repository).GetDbContextAsync();
        var transaction = context.Database.CurrentTransaction?.GetDbTransaction()
            ?? throw new InvalidOperationException("Person 写入缺少活动数据库事务。");
        using var query = context.Database.GetDbConnection().CreateCommand();
        query.Transaction = transaction;
        query.CommandText = "SELECT DB_NAME(), COUNT(*) FROM dbo.Persons WHERE Id = @id AND Name = @marker";
        var key = query.CreateParameter();
        key.ParameterName = "@id";
        key.Value = id;
        query.Parameters.Add(key);
        var name = query.CreateParameter();
        name.ParameterName = "@marker";
        name.Value = marker;
        query.Parameters.Add(name);
        using (var reader = await query.ExecuteReaderAsync())
        {
            Check(await reader.ReadAsync(), "缺少事务内 SQL 结果。");
            var count = reader.GetInt32(1);
            Emit("person-in-transaction", new { database = reader.GetString(0), id, marker, count,
                unit = units.Current.GetType().FullName, transaction = transaction.GetType().FullName });
            Check(id > 0 && count == 1, $"{marker} 在当前事务内应有一条 Person，实得 {count}。");
        }
        if (fail)
        {
            throw new ExpectedAuditRollback(marker);
        }
        return id;
    }
}

internal static class AuditRollbackProbe
{
    public static async Task Run(IIocManager ioc, string connectionString, string database, string prefix, string scenario)
    {
        var (tenantId, userId) = await AuditParameterProbe.ReadSeedAdministrator(connectionString, database);
        await RunCall(ioc, database, $"{prefix}-{scenario}", scenario == "rollback", tenantId, userId);
    }

    internal static async Task RunCall(IIocManager ioc, string database, string marker, bool fail, int tenantId, long userId)
    {
        ioc.IocContainer.Register(Component.For<IAuditedPersonService>().ImplementedBy<AuditedPersonService>());
        using var scope = ioc.IocContainer.BeginScope();
        using var session = ioc.ResolveAsDisposable<IAbpSession>();
        using var identity = session.Object.Use(tenantId, userId);
        using var service = ioc.ResolveAsDisposable<IAuditedPersonService>();
        using var storage = ioc.ResolveAsDisposable<IAuditingStore>();
        using var manager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
        var storeType = ProxyUtil.GetUnproxiedType(storage.Object);
        Check(service.Object is IProxyTargetAccessor && storeType == typeof(AuditingStore), "缺少 Castle 代理或仓储型审计存储。");
        Check(manager.Object.Current == null, "调用方不能有外层工作单元。");
        Emit("rollback-session", new { database, tenantId = session.Object.TenantId, userId = session.Object.UserId,
            marker, store = storeType.FullName, service = typeof(AuditedPersonService).FullName,
            method = nameof(IAuditedPersonService.WriteAsync) });
        try
        {
            var id = await service.Object.WriteAsync(marker, fail);
            Emit("caller-return", new { marker, id });
            Check(!fail, "预期目标异常却返回成功。");
        }
        catch (ExpectedAuditRollback error) when (fail && error.Message == marker)
        {
            Emit("caller-exception", new { marker, type = error.GetType().FullName, message = error.Message });
        }
        Check(manager.Object.Current == null, "调用后的工作单元未释放。");
    }
}

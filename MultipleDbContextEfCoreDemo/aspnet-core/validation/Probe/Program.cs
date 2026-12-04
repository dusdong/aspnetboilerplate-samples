using Abp;
using Abp.Dependency;
using Abp.Domain.Entities;
using Abp.Domain.Repositories;
using Abp.Domain.Uow;
using Abp.EntityFrameworkCore;
using Abp.EntityFrameworkCore.Repositories;
using Abp.Modules;
using Castle.DynamicProxy;
using Castle.MicroKernel.Lifestyle;
using Microsoft.Data.SqlClient;
using Microsoft.Extensions.Configuration;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Storage;
using MultipleDbContextEfCoreDemo;
using MultipleDbContextEfCoreDemo.Configuration;
using MultipleDbContextEfCoreDemo.Courses;
using MultipleDbContextEfCoreDemo.EntityFrameworkCore;
using MultipleDbContextEfCoreDemo.Migrator;
using MultipleDbContextEfCoreDemo.Migrator.DependencyInjection;
using MultipleDbContextEfCoreDemo.Persons;
using MultipleDbContextEfCoreDemo.Users;
using System.Data;
using System.Data.Common;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Transactions;

internal static class Program
{
    public static async Task<int> Main(string[] args)
    {
        if (args is ["inspect-assets"])
        {
            string? path;
            while ((path = Console.ReadLine()) is not null)
            {
                Console.WriteLine(JsonSerializer.Serialize(StartupHook.DescribeFile(path)));
            }

            return 0;
        }

        var tenantRoles = args is ["tenant-roles"];
        var auditParameters = args is ["audit-parameters" or "audit-zh"];
        var auditRollback = args is ["audit-rollback", "commit" or "rollback"];
        var tenantAuditSetup = args is ["tenant-audit", "prepare"];
        var tenantAuditCall = args is ["tenant-audit", "a" or "b", "commit" or "rollback", _, _];
        var tenantAudit = tenantAuditSetup || tenantAuditCall;
        if (args.Length != 0 && !tenantRoles && !auditParameters && !auditRollback && !tenantAudit)
        {
            throw new ArgumentException("只接受 inspect-assets、tenant-roles、audit-parameters、audit-rollback、tenant-audit 或无参数运行。");
        }

        var defaultConnection = RequiredEnv("ConnectionStrings__Default");
        var secondConnection = RequiredEnv("ConnectionStrings__Second");
        var defaultDatabase = new SqlConnectionStringBuilder(defaultConnection).InitialCatalog;
        var secondDatabase = new SqlConnectionStringBuilder(secondConnection).InitialCatalog;
        var marker = RequiredEnv("DBCONTEXT_SAMPLE_MARKER");
        Check(!string.IsNullOrEmpty(defaultDatabase) && !string.IsNullOrEmpty(secondDatabase)
            && !string.Equals(defaultDatabase, secondDatabase, StringComparison.OrdinalIgnoreCase),
            "需要指向不同的两个验收数据库。");
        Emit("runtime", new { RuntimeInformation.FrameworkDescription, architecture = RuntimeInformation.ProcessArchitecture.ToString() });
        using var bootstrapper = AbpBootstrapper.Create(tenantRoles || auditParameters || auditRollback || tenantAudit ? typeof(TenantRoleProbeModule) : typeof(ProbeModule));
        var ioc = bootstrapper.IocManager;
        try
        {
            bootstrapper.Initialize();
            if (tenantAuditSetup)
            {
                await new TenantRoleProbe(ioc, defaultConnection, defaultDatabase, marker).PrepareAuditTenants();
                return 0;
            }
            if (tenantAuditCall)
            {
                await AuditRollbackProbe.RunCall(ioc, defaultDatabase, $"{marker}-{args[1]}-{args[2]}",
                    args[2] == "rollback", int.Parse(args[3]), long.Parse(args[4]));
                return 0;
            }

            if (auditRollback)
            {
                await AuditRollbackProbe.Run(ioc, defaultConnection, defaultDatabase, marker, args[1]);
                return 0;
            }

            if (auditParameters)
            {
                await AuditParameterProbe.Run(ioc, defaultConnection, defaultDatabase, marker, args[0] == "audit-zh");
                return 0;
            }

            if (tenantRoles)
            {
                await TenantRoleProbe.Run(ioc, defaultConnection, defaultDatabase, marker);
                return 0;
            }

            using (ioc.IocContainer.BeginScope())
            using (var applicationService = ioc.ResolveAsDisposable<IUserAppService>())
            {
                Emit("application-service", new { service = applicationService.Object.GetType().FullName });
            }

            var person = new Person { Name = marker + "-person" };
            var personId = Write(ioc, person, defaultDatabase, typeof(MultipleDbContextEfCoreDemoDbContext));
            await Read<Person>(ioc, personId, person.Name, row => row.Name,
                defaultDatabase, typeof(MultipleDbContextEfCoreDemoDbContext));

            var course = new Course { Name = marker + "-course" };
            var courseId = Write(ioc, course, secondDatabase, typeof(MultipleDbContextEfCoreDemoSecondDbContext));
            await Read<Course>(ioc, courseId, course.Name, row => row.Name,
                secondDatabase, typeof(MultipleDbContextEfCoreDemoSecondDbContext));

            var personRollbackMarker = person.Name + "-rollback";
            RollbackWrite(ioc, new Person { Name = personRollbackMarker }, personRollbackMarker,
                defaultDatabase, typeof(MultipleDbContextEfCoreDemoDbContext), "dbo.Persons");

            var courseRollbackMarker = course.Name + "-rollback";
            RollbackWrite(ioc, new Course { Name = courseRollbackMarker }, courseRollbackMarker,
                secondDatabase, typeof(MultipleDbContextEfCoreDemoSecondDbContext), "dbo.Courses");

            using var scope = ioc.IocContainer.BeginScope();
            using var resolver = ioc.ResolveAsDisposable<IDbContextResolver>();
            CheckConnections<MultipleDbContextEfCoreDemoDbContext>(ioc, resolver.Object,
                defaultConnection, secondConnection, defaultDatabase);
            CheckConnections<MultipleDbContextEfCoreDemoSecondDbContext>(ioc, resolver.Object,
                secondConnection, defaultConnection, secondDatabase);
            return 0;
        }
        catch (Exception error)
        {
            Emit("probe-failure", new { error = error.ToString() });
            return 1;
        }
    }

    private static int Write<TEntity>(IIocManager ioc, TEntity entity, string expectedDatabase,
        Type expectedContext) where TEntity : class, IEntity<int>
    {
        using var scope = ioc.IocContainer.BeginScope();
        using var manager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
        using var repository = ioc.ResolveAsDisposable<IRepository<TEntity>>();
        using var unit = manager.Object.Begin(TransactionScopeOption.RequiresNew);
        var context = GetRepositoryWithDbContext(repository.Object).GetDbContext();
        ObserveRoute(repository.Object, context, "write", expectedDatabase, expectedContext);

        var id = repository.Object.InsertAndGetId(entity);
        unit.Complete();
        Check(id > 0 && id == entity.Id, "仓储写入的 ID 无效。");
        Emit("write", new { entity = typeof(TEntity).Name, id, completed = true });
        return id;
    }

    private static void RollbackWrite<TEntity>(IIocManager ioc, TEntity entity, string marker,
        string expectedDatabase, Type expectedContext, string table) where TEntity : class, IEntity<int>
    {
        var expectedFailure = new ExpectedRollbackException();
        var entityName = typeof(TEntity).Name;
        var id = 0;
        try
        {
            using var scope = ioc.IocContainer.BeginScope();
            using var manager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
            using var repository = ioc.ResolveAsDisposable<IRepository<TEntity>>();
            using var unit = manager.Object.Begin(TransactionScopeOption.RequiresNew);
            var context = GetRepositoryWithDbContext(repository.Object).GetDbContext();
            Check(context.GetType() == expectedContext, $"{entityName} 回滚场景的 DbContext 不符。");
            id = repository.Object.InsertAndGetId(entity);
            Check(id > 0 && id == entity.Id, $"{entityName} 回滚写入的 ID 无效。");

            var transaction = context.Database.CurrentTransaction?.GetDbTransaction()
                ?? throw new InvalidOperationException($"{entityName} 回滚写入缺少实际数据库事务。");
            using var command = context.Database.GetDbConnection().CreateCommand();
            command.Transaction = transaction;
            // 表名来自本探针的固定场景，业务值全部作为 SQL 参数绑定。
            command.CommandText = $"SELECT DB_NAME(), COUNT(*) FROM {table} WHERE Id = @id AND Name = @marker";
            var idParameter = command.CreateParameter();
            idParameter.ParameterName = "@id";
            idParameter.DbType = DbType.Int32;
            idParameter.Value = id;
            command.Parameters.Add(idParameter);
            var markerParameter = command.CreateParameter();
            markerParameter.ParameterName = "@marker";
            markerParameter.DbType = DbType.String;
            markerParameter.Value = marker;
            command.Parameters.Add(markerParameter);

            using var result = command.ExecuteReader();
            Check(result.Read(), $"{entityName} 回滚事务没有返回 SQL 读数。");
            var database = result.GetString(0);
            var count = result.GetInt32(1);
            Check(database == expectedDatabase && count == 1,
                $"{entityName} 回滚事务内的库名或行数不符。实际库 {database}，行数 {count}。");
            Emit("rollback-observed", new { entity = entityName, database, table, id, marker, count, transaction = true });
            throw expectedFailure;
        }
        catch (ExpectedRollbackException error) when (ReferenceEquals(error, expectedFailure))
        {
            Emit("rollback-exception", new { entity = entityName, id, marker, exception = nameof(ExpectedRollbackException) });
        }
    }

    private static async Task Read<TEntity>(IIocManager ioc, int id, string marker, Func<TEntity, string> getName,
        string expectedDatabase, Type expectedContext) where TEntity : class, IEntity<int>
    {
        using var scope = ioc.IocContainer.BeginScope();
        using var manager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
        using var repository = ioc.ResolveAsDisposable<IRepository<TEntity>>();
        using var unit = manager.Object.Begin(TransactionScopeOption.RequiresNew);
        var context = await GetRepositoryWithDbContext(repository.Object).GetDbContextAsync();
        ObserveRoute(repository.Object, context, "read", expectedDatabase, expectedContext);
        var rows = await repository.Object.GetAllListAsync();
        await unit.CompleteAsync();
        Check(rows.Select(row => (row.Id, getName(row))).SequenceEqual(new[] { (id, marker) }),
            "新工作单元读回的 ID 或标记不同。");
        Emit("read", new { entity = typeof(TEntity).Name, id, marker, count = rows.Count });
    }

    internal static IRepositoryWithDbContext GetRepositoryWithDbContext<TEntity>(IRepository<TEntity> repository)
        where TEntity : class, IEntity<int> =>
        ProxyUtil.GetUnproxiedInstance(repository) as IRepositoryWithDbContext
            ?? throw new InvalidOperationException("仓储未提供所用的 DbContext。");

    private static void ObserveRoute<TEntity>(IRepository<TEntity> repository, DbContext context, string operation,
        string expectedDatabase, Type expectedContext) where TEntity : class, IEntity<int>
    {
        var transaction = context.Database.CurrentTransaction?.GetDbTransaction();
        var database = QueryDatabase(context.Database.GetDbConnection(), transaction);
        Emit("repository-route", new
        {
            entity = typeof(TEntity).Name, operation, repository = repository.GetType().FullName,
            target = GetRepositoryWithDbContext(repository).GetType().FullName, context = context.GetType().FullName, database, transaction = transaction != null
        });
        Check(context.GetType() == expectedContext && database == expectedDatabase && transaction != null,
            "Repository route or transaction differs.");
    }

    private static void CheckConnections<TContext>(IIocManager ioc, IDbContextResolver resolver,
        string ownString, string alternateString, string expectedDatabase) where TContext : DbContext
    {
        var context = resolver.Resolve<TContext>(ownString, null);
        DbConnection connection;
        try
        {
            connection = context.Database.GetDbConnection();
            var beforeOpen = connection.State;
            context.Database.OpenConnection();
            var database = QueryDatabase(connection);
            Emit("string-before-dispose", new { context = typeof(TContext).Name, database, beforeOpen, state = connection.State });
            Check(database == expectedDatabase && beforeOpen == ConnectionState.Closed && connection.State == ConnectionState.Open,
                "Connection string selected the wrong database or state.");
        }
        finally
        {
            context.Dispose();
            ioc.Release(context);
        }

        Emit("string-after-dispose", new { context = typeof(TContext).Name, state = connection.State });
        Check(connection.State == ConnectionState.Closed, "Owned connection was not closed by context disposal.");

        using var caller = new SqlConnection(ownString);
        caller.Open();
        var externalContext = resolver.Resolve<TContext>(alternateString, caller);
        try
        {
            var resolved = externalContext.Database.GetDbConnection();
            var database = QueryDatabase(resolved);
            bool same = ReferenceEquals(caller, resolved);
            Emit("external-before-dispose", new { context = typeof(TContext).Name, database, same, state = caller.State });
            Check(database == expectedDatabase && same && caller.State == ConnectionState.Open,
                "Existing connection was not reused.");
        }
        finally
        {
            externalContext.Dispose();
            ioc.Release(externalContext);
        }

        Check(caller.State == ConnectionState.Open, "Context disposal affected caller-owned connection.");
        var afterDisposal = QueryDatabase(caller);
        Emit("external-after-dispose", new { context = typeof(TContext).Name, database = afterDisposal, state = caller.State });
        Check(afterDisposal == expectedDatabase, "Caller query hit an unexpected database after disposing the context.");
        caller.Close();
        Emit("external-after-caller-close", new { context = typeof(TContext).Name, state = caller.State });
        Check(caller.State == ConnectionState.Closed, "调用方无法关闭外部连接。");
        caller.Dispose();
        Emit("external-after-caller-dispose", new { context = typeof(TContext).Name, state = caller.State });
        Check(caller.State == ConnectionState.Closed, "Caller could not dispose own connection.");
    }

    internal static string QueryDatabase(DbConnection connection, DbTransaction? transaction = null)
    {
        using var cmd = connection.CreateCommand();
        cmd.Transaction = transaction;
        cmd.CommandText = "SELECT DB_NAME()";
        return (string)cmd.ExecuteScalar()!;
    }

    internal static void Check(bool condition, string message)
    {
        if (!condition)
        {
            throw new InvalidOperationException(message);
        }
    }

    private static string RequiredEnv(string name) =>
        Environment.GetEnvironmentVariable(name) ?? throw new InvalidOperationException($"Missing {name}.");

    internal static void Emit(string observation, object data) =>
        Console.WriteLine(JsonSerializer.Serialize(new { observation, data }));

    private sealed class ExpectedRollbackException : Exception;
}

[DependsOn(typeof(MultipleDbContextEfCoreDemoApplicationModule), typeof(MultipleDbContextEfCoreDemoMigratorModule))]
public sealed class ProbeModule : AbpModule;

[DependsOn(typeof(MultipleDbContextEfCoreDemoApplicationModule), typeof(MultipleDbContextEfCoreDemoEntityFrameworkModule))]
public sealed class TenantRoleProbeModule : AbpModule
{
    public TenantRoleProbeModule(MultipleDbContextEfCoreDemoEntityFrameworkModule entityFrameworkModule)
    {
        var configuration = AppConfigurations.Get(AppContext.BaseDirectory);
        entityFrameworkModule.SkipDbSeed = true;
        entityFrameworkModule.SecondConnectionString =
            configuration.GetConnectionString(MultipleDbContextEfCoreDemoConsts.SecondConnectionStringName);
    }

    public override void PreInitialize()
    {
        Configuration.DefaultNameOrConnectionString = AppConfigurations.Get(AppContext.BaseDirectory)
            .GetConnectionString(MultipleDbContextEfCoreDemoConsts.ConnectionStringName);
        Configuration.BackgroundJobs.IsJobExecutionEnabled = false;
        // 租户服务授予权限后，由正常的实体变更事件使角色权限缓存失效。
        Configuration.EventBus.UseDefaultEventBus = false;
    }

    public override void Initialize() => ServiceCollectionRegistrar.Register(IocManager);
}

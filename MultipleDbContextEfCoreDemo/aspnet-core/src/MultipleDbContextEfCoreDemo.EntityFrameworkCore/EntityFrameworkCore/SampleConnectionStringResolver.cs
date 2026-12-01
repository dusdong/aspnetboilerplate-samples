using System;
using System.Threading.Tasks;
using Abp.Configuration.Startup;
using Abp.Domain.Uow;
using Abp.MultiTenancy;
using Abp.Zero.EntityFrameworkCore;

namespace MultipleDbContextEfCoreDemo.EntityFrameworkCore
{
    public class SampleConnectionStringResolver : DbPerTenantConnectionStringResolver
    {
        private readonly string _secondConnectionString;

        public SampleConnectionStringResolver(
            IAbpStartupConfiguration configuration,
            ICurrentUnitOfWorkProvider currentUnitOfWorkProvider,
            ITenantCache tenantCache,
            string secondConnectionString)
            : base(configuration, currentUnitOfWorkProvider, tenantCache)
        {
            _secondConnectionString = secondConnectionString;
        }

        public override string GetNameOrConnectionString(DbPerTenantConnectionStringResolveArgs args)
        {
            return IsSecondContext(args) ? GetSecondConnectionString() : base.GetNameOrConnectionString(args);
        }

        public override Task<string> GetNameOrConnectionStringAsync(DbPerTenantConnectionStringResolveArgs args)
        {
            return IsSecondContext(args)
                ? Task.FromResult(GetSecondConnectionString())
                : base.GetNameOrConnectionStringAsync(args);
        }

        private static bool IsSecondContext(ConnectionStringResolveArgs args)
        {
            return args.TryGetValue("DbContextType", out var contextType) &&
                   Equals(contextType, typeof(MultipleDbContextEfCoreDemoSecondDbContext));
        }

        private string GetSecondConnectionString()
        {
            return !string.IsNullOrWhiteSpace(_secondConnectionString)
                ? _secondConnectionString
                : throw new InvalidOperationException("Configuration file should contain a connection string named 'Second'.");
        }
    }
}

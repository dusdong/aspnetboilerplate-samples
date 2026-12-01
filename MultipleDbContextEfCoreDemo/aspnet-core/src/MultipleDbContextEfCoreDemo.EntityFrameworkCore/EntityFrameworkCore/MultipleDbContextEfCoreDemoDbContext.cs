using Microsoft.EntityFrameworkCore;
using Abp.Auditing;
using Abp.Zero.EntityFrameworkCore;
using MultipleDbContextEfCoreDemo.Authorization.Roles;
using MultipleDbContextEfCoreDemo.Authorization.Users;
using MultipleDbContextEfCoreDemo.MultiTenancy;
using MultipleDbContextEfCoreDemo.Persons;

namespace MultipleDbContextEfCoreDemo.EntityFrameworkCore
{
    // 1. DbContext
    public class MultipleDbContextEfCoreDemoDbContext : AbpZeroDbContext<Tenant, Role, User, MultipleDbContextEfCoreDemoDbContext>
    {
        /* Define a DbSet for each entity of the application */
        public virtual DbSet<Person> Persons { get; set; }

        static MultipleDbContextEfCoreDemoDbContext()
        {
            // 历史迁移将审计参数列定义为 nvarchar(1024)，模型与审计写入沿用同一上限。
            AuditLog.MaxParametersLength = 1024;
        }

        public MultipleDbContextEfCoreDemoDbContext(DbContextOptions<MultipleDbContextEfCoreDemoDbContext> options)
            : base(options)
        {
        }
    }
}

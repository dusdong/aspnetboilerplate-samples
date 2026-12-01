using Abp.Domain.Uow;
using Abp.EntityFrameworkCore.Configuration;
using Abp.MultiTenancy;
using Abp.Modules;
using Abp.Reflection.Extensions;
using Abp.Zero.EntityFrameworkCore;
using Castle.MicroKernel.Registration;
using MultipleDbContextEfCoreDemo.EntityFrameworkCore.Seed;

namespace MultipleDbContextEfCoreDemo.EntityFrameworkCore
{
    [DependsOn(
        typeof(MultipleDbContextEfCoreDemoCoreModule), 
        typeof(AbpZeroCoreEntityFrameworkCoreModule))]
    public class MultipleDbContextEfCoreDemoEntityFrameworkModule : AbpModule
    {
        /* Used it tests to skip dbcontext registration, in order to use in-memory database of EF Core */
        public bool SkipDbContextRegistration { get; set; }

        public bool SkipDbSeed { get; set; }

        public string SecondConnectionString { get; set; }

        public override void PreInitialize()
        {
            if (!SkipDbContextRegistration)
            {
                Configuration.ReplaceService(typeof(IConnectionStringResolver), () =>
                    IocManager.IocContainer.Register(
                        Component.For<IConnectionStringResolver, IDbPerTenantConnectionStringResolver>()
                            .ImplementedBy<SampleConnectionStringResolver>()
                            .DependsOn(Dependency.OnValue("secondConnectionString", SecondConnectionString))
                            .LifestyleTransient()));

                // Configure first DbContext
                Configuration.Modules.AbpEfCore().AddDbContext<MultipleDbContextEfCoreDemoDbContext>(options =>
                {
                    if (options.ExistingConnection != null)
                    {
                        MultipleDbContextEfCoreDemoDbContextConfigurer.Configure(options.DbContextOptions, options.ExistingConnection);
                    }
                    else
                    {
                        MultipleDbContextEfCoreDemoDbContextConfigurer.Configure(options.DbContextOptions, options.ConnectionString);
                    }
                });

                Configuration.Modules.AbpEfCore().AddDbContext<MultipleDbContextEfCoreDemoSecondDbContext>(options =>
                {
                    if (options.ExistingConnection != null)
                    {
                        MultipleDbContextEfCoreDemoSecondDbContextConfigurer.Configure(options.DbContextOptions, options.ExistingConnection);
                    }
                    else
                    {
                        MultipleDbContextEfCoreDemoSecondDbContextConfigurer.Configure(options.DbContextOptions, options.ConnectionString);
                    }
                });
            }
        }

        public override void Initialize()
        {
            IocManager.RegisterAssemblyByConvention(typeof(MultipleDbContextEfCoreDemoEntityFrameworkModule).GetAssembly());
        }

        public override void PostInitialize()
        {
            if (!SkipDbSeed)
            {
                SeedHelper.SeedHostDb(IocManager);
            }
        }
    }
}

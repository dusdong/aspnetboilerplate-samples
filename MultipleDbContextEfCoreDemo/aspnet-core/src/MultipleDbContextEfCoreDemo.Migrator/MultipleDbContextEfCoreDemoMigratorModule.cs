using Microsoft.Extensions.Configuration;
using Castle.MicroKernel.Registration;
using Abp.Events.Bus;
using Abp.Modules;
using Abp.Reflection.Extensions;
using MultipleDbContextEfCoreDemo.Configuration;
using MultipleDbContextEfCoreDemo.EntityFrameworkCore;
using MultipleDbContextEfCoreDemo.Migrator.DependencyInjection;

namespace MultipleDbContextEfCoreDemo.Migrator
{
    [DependsOn(typeof(MultipleDbContextEfCoreDemoEntityFrameworkModule))]
    public class MultipleDbContextEfCoreDemoMigratorModule : AbpModule
    {
        private readonly IConfigurationRoot _appConfiguration;
        private readonly MultipleDbContextEfCoreDemoEntityFrameworkModule _entityFrameworkModule;

        public MultipleDbContextEfCoreDemoMigratorModule(MultipleDbContextEfCoreDemoEntityFrameworkModule abpProjectNameEntityFrameworkModule)
        {
            _entityFrameworkModule = abpProjectNameEntityFrameworkModule;
            _entityFrameworkModule.SkipDbSeed = true;

            _appConfiguration = AppConfigurations.Get(
                typeof(MultipleDbContextEfCoreDemoMigratorModule).GetAssembly().GetDirectoryPathOrNull()
            );
        }

        public override void PreInitialize()
        {
            Configuration.DefaultNameOrConnectionString = _appConfiguration.GetConnectionString(
                MultipleDbContextEfCoreDemoConsts.ConnectionStringName
            );

            _entityFrameworkModule.SecondConnectionString = _appConfiguration.GetConnectionString(
                MultipleDbContextEfCoreDemoConsts.SecondConnectionStringName
            );

            Configuration.BackgroundJobs.IsJobExecutionEnabled = false;
            Configuration.ReplaceService(
                typeof(IEventBus), 
                () => IocManager.IocContainer.Register(
                    Component.For<IEventBus>().Instance(NullEventBus.Instance)
                )
            );
        }

        public override void Initialize()
        {
            IocManager.RegisterAssemblyByConvention(typeof(MultipleDbContextEfCoreDemoMigratorModule).GetAssembly());
            ServiceCollectionRegistrar.Register(IocManager);
        }
    }
}

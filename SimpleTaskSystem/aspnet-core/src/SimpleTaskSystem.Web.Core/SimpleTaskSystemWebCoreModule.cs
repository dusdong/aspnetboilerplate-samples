using System;
using System.Text;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.Configuration;
using Microsoft.IdentityModel.Tokens;
using Abp.AspNetCore;
using Abp.AspNetCore.Configuration;
using Abp.AspNetCore.SignalR;
using Abp.Modules;
using Abp.Reflection.Extensions;
using Abp.Zero.Configuration;
using SimpleTaskSystem.Authentication.JwtBearer;
using SimpleTaskSystem.Configuration;
using SimpleTaskSystem.EntityFrameworkCore;
using Microsoft.AspNetCore.Mvc.ApplicationParts;

namespace SimpleTaskSystem
{
    [DependsOn(
         typeof(SimpleTaskSystemApplicationModule),
         typeof(SimpleTaskSystemEntityFrameworkModule),
         typeof(AbpAspNetCoreModule)
        ,typeof(AbpAspNetCoreSignalRModule)
     )]
    public class SimpleTaskSystemWebCoreModule : AbpModule
    {
        private readonly IWebHostEnvironment _env;
        private readonly IConfigurationRoot _appConfiguration;

        public SimpleTaskSystemWebCoreModule(IWebHostEnvironment env)
        {
            _env = env;
            _appConfiguration = env.GetAppConfiguration();
        }

        public override void PreInitialize()
        {
            Configuration.DefaultNameOrConnectionString = _appConfiguration.GetConnectionString(
                SimpleTaskSystemConsts.ConnectionStringName
            );

            // Use database for language management
            Configuration.Modules.Zero().LanguageManagement.EnableDbLocalization();

            Configuration.Modules.AbpAspNetCore()
                 .CreateControllersForAppServices(
                     typeof(SimpleTaskSystemApplicationModule).GetAssembly()
                 );

            ConfigureTokenAuth();
        }

        private void ConfigureTokenAuth()
        {
            IocManager.Register<TokenAuthConfiguration>();
            var tokenAuthConfig = IocManager.Resolve<TokenAuthConfiguration>();

            tokenAuthConfig.SecurityKey = new SymmetricSecurityKey(Encoding.ASCII.GetBytes(_appConfiguration["Authentication:JwtBearer:SecurityKey"]));
            tokenAuthConfig.Issuer = _appConfiguration["Authentication:JwtBearer:Issuer"];
            tokenAuthConfig.Audience = _appConfiguration["Authentication:JwtBearer:Audience"];
            tokenAuthConfig.SigningCredentials = new SigningCredentials(tokenAuthConfig.SecurityKey, SecurityAlgorithms.HmacSha256);
            tokenAuthConfig.Expiration = TimeSpan.FromDays(1);
            tokenAuthConfig.IdentitySessionEnabled = _appConfiguration.GetValue<bool>(IdentitySession.Section + ":IsEnabled");
            if (tokenAuthConfig.IdentitySessionEnabled)
            {
                if (!_appConfiguration.GetValue<bool>("Authentication:JwtBearer:IsEnabled"))
                {
                    throw new InvalidOperationException("Identity session requires JWT bearer authentication.");
                }

                tokenAuthConfig.IdentitySessionAccessTokenLifetime = ReadLifetime(IdentitySession.Section + ":AccessTokenLifetimeSeconds", 900);
                tokenAuthConfig.IdentitySessionLifetime = ReadLifetime(IdentitySession.Section + ":LifetimeSeconds", 28800);
                tokenAuthConfig.RememberedIdentitySessionLifetime = ReadLifetime(IdentitySession.Section + ":RememberedLifetimeSeconds", 604800);
                tokenAuthConfig.IdentitySessionOrigins = IdentitySession.GetCorsOrigins(_appConfiguration);
            }
        }

        private TimeSpan ReadLifetime(string key, int fallbackSeconds)
        {
            var seconds = _appConfiguration.GetValue(key, fallbackSeconds);
            if (seconds <= 0)
            {
                throw new InvalidOperationException($"'{key}' must be positive.");
            }

            return TimeSpan.FromSeconds(seconds);
        }

        public override void Initialize()
        {
            IocManager.RegisterAssemblyByConvention(typeof(SimpleTaskSystemWebCoreModule).GetAssembly());
        }

        public override void PostInitialize()
        {
            IocManager.Resolve<ApplicationPartManager>()
                .AddApplicationPartsIfNotAddedBefore(typeof(SimpleTaskSystemWebCoreModule).Assembly);
        }
    }
}

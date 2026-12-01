using Microsoft.AspNetCore.Identity;
using System.Security.Claims;
using System.Threading.Tasks;
using Abp.Authorization;
using Abp.Authorization.Users;
using Abp.Configuration;
using Abp.Configuration.Startup;
using Abp.Dependency;
using Abp.Domain.Repositories;
using Abp.Domain.Uow;
using Abp.Zero.Configuration;
using SimpleTaskSystem.Authorization.Roles;
using SimpleTaskSystem.Authorization.Users;
using SimpleTaskSystem.MultiTenancy;

namespace SimpleTaskSystem.Authorization
{
    public class LogInManager : AbpLogInManager<Tenant, Role, User>
    {
        public LogInManager(
            UserManager userManager, 
            IMultiTenancyConfig multiTenancyConfig,
            IRepository<Tenant> tenantRepository,
            IUnitOfWorkManager unitOfWorkManager,
            ISettingManager settingManager, 
            IRepository<UserLoginAttempt, long> userLoginAttemptRepository, 
            IUserManagementConfig userManagementConfig,
            IIocResolver iocResolver,
            IPasswordHasher<User> passwordHasher, 
            RoleManager roleManager,
            UserClaimsPrincipalFactory claimsPrincipalFactory) 
            : base(
                  userManager, 
                  multiTenancyConfig,
                  tenantRepository, 
                  unitOfWorkManager, 
                  settingManager, 
                  userLoginAttemptRepository, 
                  userManagementConfig, 
                  iocResolver, 
                  passwordHasher, 
                  roleManager, 
                  claimsPrincipalFactory)
        {
        }

        [UnitOfWork]
        public virtual async Task<AbpLoginResult<Tenant, User>> RefreshLoginAsync(
            ClaimsPrincipal principal, int? tenantId, Identity.SignInManager signInManager)
        {
            Tenant tenant = null;
            if (tenantId.HasValue)
            {
                using (UnitOfWorkManager.Current.SetTenantId(null))
                {
                    tenant = await TenantRepository.FirstOrDefaultAsync(tenantId.Value);
                    if (tenant == null || !tenant.IsActive)
                    {
                        return null;
                    }
                }
            }

            using (UnitOfWorkManager.Current.SetTenantId(tenantId))
            {
                await UserManager.InitializeOptionsAsync(tenantId);
                var user = await signInManager.ValidateSecurityStampAsync(principal);
                if (user == null || user.TenantId != tenantId || await UserManager.IsLockedOutAsync(user))
                {
                    return null;
                }

                return await CreateLoginResultAsync(user, tenant);
            }
        }
    }
}

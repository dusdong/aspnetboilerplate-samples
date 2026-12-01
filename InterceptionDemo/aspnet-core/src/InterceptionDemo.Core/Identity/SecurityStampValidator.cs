#if !NET10_0_OR_GREATER
using Microsoft.AspNetCore.Authentication;
#endif
using Microsoft.AspNetCore.Identity;
using Microsoft.Extensions.Options;
using Abp.Authorization;
using InterceptionDemo.Authorization.Roles;
using InterceptionDemo.Authorization.Users;
using InterceptionDemo.MultiTenancy;
using Microsoft.Extensions.Logging;
using Abp.Domain.Uow;

namespace InterceptionDemo.Identity
{
    public class SecurityStampValidator : AbpSecurityStampValidator<Tenant, Role, User>
    {
        public SecurityStampValidator(
            IOptions<SecurityStampValidatorOptions> options,
            SignInManager signInManager,
#if !NET10_0_OR_GREATER
            ISystemClock systemClock,
#endif
            ILoggerFactory loggerFactory,
            IUnitOfWorkManager unitOfWorkManager)
#if NET10_0_OR_GREATER
            : base(options, signInManager, loggerFactory, unitOfWorkManager)
#else
            : base(options, signInManager, systemClock, loggerFactory, unitOfWorkManager)
#endif
        {
        }
    }
}

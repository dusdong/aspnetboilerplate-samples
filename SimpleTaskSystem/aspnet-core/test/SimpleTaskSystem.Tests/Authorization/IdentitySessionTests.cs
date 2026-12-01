using System;
using System.Linq;
using System.Security.Claims;
using System.Threading.Tasks;
using Abp.Authorization;
using Microsoft.EntityFrameworkCore;
using SimpleTaskSystem.Authorization;
using SimpleTaskSystem.Identity;
using Xunit;

namespace SimpleTaskSystem.Tests.Authorization
{
    public class IdentitySessionTests : SimpleTaskSystemTestBase
    {
        [Fact]
        public async Task RefreshReturnsTheSameTenantUser()
        {
            var principal = await CreateSessionPrincipal();
            var result = await Resolve<LogInManager>().RefreshLoginAsync(
                principal, AbpSession.TenantId, Resolve<SignInManager>());

            Assert.Equal(AbpLoginResultType.Success, result.Result);
            Assert.Equal(AbpSession.UserId, result.User.Id);
            Assert.Equal(AbpSession.TenantId, result.User.TenantId);
        }

        [Fact]
        public async Task RefreshRejectsARevokedSecurityStamp()
        {
            var principal = await CreateSessionPrincipal();
            UsingDbContext(context =>
                context.Users.Single(user => user.Id == AbpSession.UserId).SecurityStamp = Guid.NewGuid().ToString());

            var result = await Resolve<LogInManager>().RefreshLoginAsync(
                principal, AbpSession.TenantId, Resolve<SignInManager>());

            Assert.Null(result);
        }

        [Fact]
        public async Task RefreshRejectsAnInactiveUser()
        {
            var principal = await CreateSessionPrincipal();
            UsingDbContext(context => context.Users.Single(user => user.Id == AbpSession.UserId).IsActive = false);

            var result = await Resolve<LogInManager>().RefreshLoginAsync(
                principal, AbpSession.TenantId, Resolve<SignInManager>());

            Assert.Equal(AbpLoginResultType.UserIsNotActive, result.Result);
        }

        [Fact]
        public async Task RefreshRejectsAnInactiveTenant()
        {
            var principal = await CreateSessionPrincipal();
            UsingDbContext(context => context.Tenants.Single(tenant => tenant.Id == AbpSession.TenantId).IsActive = false);

            var result = await Resolve<LogInManager>().RefreshLoginAsync(
                principal, AbpSession.TenantId, Resolve<SignInManager>());

            Assert.Null(result);
        }

        [Fact]
        public async Task RefreshRejectsALockedUser()
        {
            var principal = await CreateSessionPrincipal();
            await UsingDbContextAsync(async context =>
            {
                var user = await context.Users.SingleAsync(user => user.Id == AbpSession.UserId);
                user.IsLockoutEnabled = true;
                user.LockoutEndDateUtc = DateTime.UtcNow.AddMinutes(5);
            });

            var result = await Resolve<LogInManager>().RefreshLoginAsync(
                principal, AbpSession.TenantId, Resolve<SignInManager>());

            Assert.Null(result);
        }

        private async Task<ClaimsPrincipal> CreateSessionPrincipal()
        {
            return await Resolve<SignInManager>().CreateUserPrincipalAsync(await GetCurrentUserAsync());
        }
    }
}

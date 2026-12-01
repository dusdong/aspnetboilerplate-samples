using System;
using System.Collections.Generic;
using System.Globalization;
using System.IdentityModel.Tokens.Jwt;
using System.Linq;
using System.Security.Claims;
using System.Threading.Tasks;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Abp.Auditing;
using Abp.Authorization;
using Abp.Authorization.Users;
using Abp.MultiTenancy;
using Abp.Runtime.Security;
using Abp.Web.Models;
using SimpleTaskSystem.Identity;
using SimpleTaskSystem.Authentication.JwtBearer;
using SimpleTaskSystem.Authorization;
using SimpleTaskSystem.Authorization.Users;
using SimpleTaskSystem.Models.TokenAuth;
using SimpleTaskSystem.MultiTenancy;

namespace SimpleTaskSystem.Controllers
{
    [Route("api/[controller]/[action]")]
    [ResponseCache(Location = ResponseCacheLocation.None, NoStore = true)]
    [DisableAuditing]
    public class TokenAuthController : SimpleTaskSystemControllerBase
    {
        private readonly LogInManager _logInManager;
        private readonly ITenantCache _tenantCache;
        private readonly AbpLoginResultTypeHelper _abpLoginResultTypeHelper;
        private readonly TokenAuthConfiguration _configuration;
        private readonly SignInManager _signInManager;

        public TokenAuthController(
            LogInManager logInManager,
            ITenantCache tenantCache,
            AbpLoginResultTypeHelper abpLoginResultTypeHelper,
            TokenAuthConfiguration configuration,
            SignInManager signInManager)
        {
            _logInManager = logInManager;
            _tenantCache = tenantCache;
            _abpLoginResultTypeHelper = abpLoginResultTypeHelper;
            _configuration = configuration;
            _signInManager = signInManager;
        }

        [HttpPost]
        public async Task<AuthenticateResultModel> Authenticate([FromBody] AuthenticateModel model)
        {
            var signInToSession = _configuration.IdentitySessionEnabled &&
                Request.Headers.ContainsKey(IdentitySession.Header);
            if (signInToSession && !IdentitySession.IsTrustedRequest(Request, _configuration.IdentitySessionOrigins))
            {
                Response.StatusCode = StatusCodes.Status403Forbidden;
                return null;
            }

            var loginResult = await GetLoginResultAsync(
                model.UserNameOrEmailAddress,
                model.Password,
                GetTenancyNameOrNull()
            );

            if (signInToSession)
            {
                if (!IdentitySession.TryReadTenant(Request, out var tenantId) || tenantId != loginResult.User.TenantId)
                {
                    Response.StatusCode = StatusCodes.Status403Forbidden;
                    return null;
                }

                await HttpContext.SignInAsync(IdentitySession.Scheme, new ClaimsPrincipal(loginResult.Identity),
                    new AuthenticationProperties
                    {
                        IsPersistent = model.RememberClient,
                        ExpiresUtc = DateTimeOffset.UtcNow.Add(model.RememberClient
                            ? _configuration.RememberedIdentitySessionLifetime
                            : _configuration.IdentitySessionLifetime)
                    });
            }

            return CreateAuthenticateResult(loginResult, signInToSession
                ? _configuration.IdentitySessionAccessTokenLifetime
                : _configuration.Expiration);
        }

        [HttpPost(IdentitySession.CookiePath + "/Refresh")]
        [DontWrapResult]
        public async Task<IActionResult> Refresh()
        {
            if (!_configuration.IdentitySessionEnabled)
            {
                return NotFound();
            }

            if (!IdentitySession.IsTrustedRequest(Request, _configuration.IdentitySessionOrigins) ||
                !IdentitySession.TryReadTenant(Request, out var tenantId))
            {
                return StatusCode(StatusCodes.Status403Forbidden);
            }

            var session = await HttpContext.AuthenticateAsync(IdentitySession.Scheme);
            if (!session.Succeeded)
            {
                return Unauthorized();
            }

            if (!IsSessionTenant(session.Principal, tenantId))
            {
                return Unauthorized();
            }

            var loginResult = await _logInManager.RefreshLoginAsync(session.Principal, tenantId, _signInManager);
            if (loginResult?.Result != AbpLoginResultType.Success)
            {
                await HttpContext.SignOutAsync(IdentitySession.Scheme);
                return Unauthorized();
            }

            var tokens = CreateAuthenticateResult(loginResult, _configuration.IdentitySessionAccessTokenLifetime);
            return Json(new
            {
                tokens.AccessToken,
                tokens.EncryptedAccessToken,
                tokens.ExpireInSeconds,
                session.Properties.IsPersistent
            });
        }

        [HttpPost(IdentitySession.CookiePath + "/Logout")]
        [DontWrapResult]
        public async Task<IActionResult> Logout()
        {
            if (!_configuration.IdentitySessionEnabled)
            {
                return NotFound();
            }

            if (!IdentitySession.IsTrustedRequest(Request, _configuration.IdentitySessionOrigins) ||
                !IdentitySession.TryReadTenant(Request, out var tenantId))
            {
                return StatusCode(StatusCodes.Status403Forbidden);
            }

            var session = await HttpContext.AuthenticateAsync(IdentitySession.Scheme);
            if (session.Succeeded && !IsSessionTenant(session.Principal, tenantId))
            {
                return Unauthorized();
            }

            await HttpContext.SignOutAsync(IdentitySession.Scheme);
            return NoContent();
        }

        private static bool IsSessionTenant(ClaimsPrincipal principal, int? tenantId)
        {
            return principal.FindFirstValue(AbpClaimTypes.TenantId) == tenantId?.ToString(CultureInfo.InvariantCulture);
        }

        private AuthenticateResultModel CreateAuthenticateResult(AbpLoginResult<Tenant, User> loginResult, TimeSpan lifetime)
        {
            var accessToken = CreateAccessToken(CreateJwtClaims(loginResult.Identity), lifetime);

            return new AuthenticateResultModel
            {
                AccessToken = accessToken,
                EncryptedAccessToken = GetEncryptedAccessToken(accessToken),
                ExpireInSeconds = (int)lifetime.TotalSeconds,
                UserId = loginResult.User.Id
            };
        }

        private string GetTenancyNameOrNull()
        {
            if (!AbpSession.TenantId.HasValue)
            {
                return null;
            }

            return _tenantCache.GetOrNull(AbpSession.TenantId.Value)?.TenancyName;
        }

        private async Task<AbpLoginResult<Tenant, User>> GetLoginResultAsync(string usernameOrEmailAddress, string password, string tenancyName)
        {
            var loginResult = await _logInManager.LoginAsync(usernameOrEmailAddress, password, tenancyName);

            switch (loginResult.Result)
            {
                case AbpLoginResultType.Success:
                    return loginResult;
                default:
                    throw _abpLoginResultTypeHelper.CreateExceptionForFailedLoginAttempt(loginResult.Result, usernameOrEmailAddress, tenancyName);
            }
        }

        private string CreateAccessToken(IEnumerable<Claim> claims, TimeSpan expiration)
        {
            var now = DateTime.UtcNow;

            var jwtSecurityToken = new JwtSecurityToken(
                issuer: _configuration.Issuer,
                audience: _configuration.Audience,
                claims: claims,
                notBefore: now,
                expires: now.Add(expiration),
                signingCredentials: _configuration.SigningCredentials
            );

            return new JwtSecurityTokenHandler().WriteToken(jwtSecurityToken);
        }

        private static List<Claim> CreateJwtClaims(ClaimsIdentity identity)
        {
            var claims = identity.Claims.ToList();
            var nameIdClaim = claims.First(c => c.Type == ClaimTypes.NameIdentifier);

            // Specifically add the jti (random nonce), iat (issued timestamp), and sub (subject/user) claims.
            claims.AddRange(new[]
            {
                new Claim(JwtRegisteredClaimNames.Sub, nameIdClaim.Value),
                new Claim(JwtRegisteredClaimNames.Jti, Guid.NewGuid().ToString()),
                new Claim(JwtRegisteredClaimNames.Iat, DateTimeOffset.Now.ToUnixTimeSeconds().ToString(), ClaimValueTypes.Integer64)
            });

            return claims;
        }

        private string GetEncryptedAccessToken(string accessToken)
        {
            return SimpleStringCipher.Instance.Encrypt(accessToken);
        }
    }
}

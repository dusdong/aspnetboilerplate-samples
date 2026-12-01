using System;
using Microsoft.IdentityModel.Tokens;

namespace SimpleTaskSystem.Authentication.JwtBearer
{
    public class TokenAuthConfiguration
    {
        public SymmetricSecurityKey SecurityKey { get; set; }

        public string Issuer { get; set; }

        public string Audience { get; set; }

        public SigningCredentials SigningCredentials { get; set; }

        public TimeSpan Expiration { get; set; }

        public bool IdentitySessionEnabled { get; set; }

        public TimeSpan IdentitySessionAccessTokenLifetime { get; set; }

        public TimeSpan IdentitySessionLifetime { get; set; }

        public TimeSpan RememberedIdentitySessionLifetime { get; set; }

        public string[] IdentitySessionOrigins { get; set; }
    }
}

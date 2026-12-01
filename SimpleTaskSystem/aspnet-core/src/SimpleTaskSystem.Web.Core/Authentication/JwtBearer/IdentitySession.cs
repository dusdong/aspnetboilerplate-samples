using System;
using System.Globalization;
using System.Linq;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Net.Http.Headers;

namespace SimpleTaskSystem.Authentication.JwtBearer
{
    public static class IdentitySession
    {
        public const string Section = "Authentication:IdentitySession";
        public const string Scheme = "SimpleTaskSystem.IdentitySession";
        public const string CookiePath = "/api/TokenAuth/Session";
        public const string Header = "X-SimpleTaskSystem-Identity-Session";
        public const string TenantHeader = "Abp.TenantId";

        public static string[] GetCorsOrigins(IConfiguration configuration)
        {
            return (configuration["App:CorsOrigins"] ?? "")
                .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                .Select(origin => origin.TrimEnd('/'))
                .ToArray();
        }

        public static bool IsTrustedRequest(HttpRequest request, string[] allowedOrigins)
        {
            var originHeader = request.Headers[HeaderNames.Origin];
            var sessionHeader = request.Headers[Header];
            return request.IsHttps &&
                sessionHeader.Count == 1 && sessionHeader[0] == "1" &&
                originHeader.Count == 1 && originHeader[0].StartsWith("https://", StringComparison.Ordinal) &&
                allowedOrigins.Contains(originHeader[0], StringComparer.Ordinal) &&
                !request.Headers.ContainsKey(HeaderNames.Authorization);
        }

        public static bool TryReadTenant(HttpRequest request, out int? tenantId)
        {
            tenantId = null;
            var header = request.Headers[TenantHeader];
            if (header.Count == 0)
            {
                return true;
            }

            if (header.Count != 1 || !int.TryParse(header[0], NumberStyles.None, CultureInfo.InvariantCulture, out var id) || id <= 0)
            {
                return false;
            }

            tenantId = id;
            return true;
        }
    }
}

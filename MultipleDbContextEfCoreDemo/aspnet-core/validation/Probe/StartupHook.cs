using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Loader;
using System.Runtime.Versioning;
using System.Security.Cryptography;
using System.Text.Json;

internal static class StartupHook
{
    public static void Initialize()
    {
        var output = Environment.GetEnvironmentVariable("DBCONTEXT_SAMPLE_ASSEMBLIES")
            ?? throw new InvalidOperationException("缺少程序集证据路径。");

        AppDomain.CurrentDomain.ProcessExit += (_, _) =>
        {
            var assemblies = AppDomain.CurrentDomain.GetAssemblies()
                .Where(assembly => !assembly.IsDynamic && IsRelevant(assembly.GetName().Name))
                .Select(assembly => new
                {
                    assembly.FullName,
                    assembly.Location,
                    targetFramework = assembly.GetCustomAttribute<TargetFrameworkAttribute>()?.FrameworkName,
                    defaultLoadContext = AssemblyLoadContext.GetLoadContext(assembly) == AssemblyLoadContext.Default,
                    disk = DescribeFile(assembly.Location)
                }).OrderBy(row => row.FullName).ToArray();
            using var file = new FileStream(output, FileMode.CreateNew);
            JsonSerializer.Serialize(file, new
            {
                RuntimeInformation.FrameworkDescription,
                architecture = RuntimeInformation.ProcessArchitecture.ToString(),
                RuntimeInformation.RuntimeIdentifier,
                assemblies
            });
        };
    }

    internal static object DescribeFile(string path)
    {
        var fileVersion = FileVersionInfo.GetVersionInfo(path);
        var identity = AssemblyName.GetAssemblyName(path);
        using var file = File.OpenRead(path);
        return new
        {
            path,
            fullName = identity.FullName,
            version = identity.Version?.ToString(),
            fileVersion = $"{fileVersion.FileMajorPart}.{fileVersion.FileMinorPart}.{fileVersion.FileBuildPart}.{fileVersion.FilePrivatePart}",
            sha256 = Convert.ToHexString(SHA256.HashData(file)).ToLowerInvariant()
        };
    }

    private static bool IsRelevant(string? name)
    {
        return name is "Abp" or "AutoMapper" or "AutoMapper.Collection" or "Microsoft.Data.SqlClient" ||
               name?.StartsWith("Abp.", StringComparison.Ordinal) == true ||
               name?.StartsWith("Microsoft.EntityFrameworkCore", StringComparison.Ordinal) == true;
    }
}

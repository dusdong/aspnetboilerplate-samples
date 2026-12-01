# 默认计时拦截器验收

定向入口使用实际的 `InterceptionDemoApplicationModule` 和 Castle 容器，运行 INT-01 至 INT-05 的十个调用场景。它覆盖代理参与、同步返回、两种异步完成顺序及同步和异步异常传播。

| 组合 | MSBuild 参数 | 需要的共享运行时 |
| --- | --- | --- |
| 原版 | 省略 | .NET 与 ASP.NET Core 8.0 |
| R5 | `-p:R5Sample=true` | .NET 与 ASP.NET Core 10.0 |

使用 .NET SDK 10.0.404，从样例的 `aspnet-core` 目录在 Bash 中执行。每次调用独立还原和构建。若构建 SDK 所在的 dotnet 缺少某组共享运行时，可用 `RUNTIME_DOTNET` 指定装有对应运行时的 dotnet。

```bash
run_probe() (
  set -euo pipefail
  project="$PWD/validation/InterceptionProbe/InterceptionProbe.csproj"
  work="$(mktemp -d "${TMPDIR:-/tmp}/interception-probe.XXXXXXXX")"
  trap 'rm -rf -- "$work"' EXIT
  export NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache"
  export NUGET_SCRATCH="$work/nuget-scratch" DOTNET_CLI_HOME="$work/dotnet-cli"
  export DOTNET_ROLL_FORWARD=LatestPatch
  cd "$work"
  cat > global.json <<'EOF'
{"sdk":{"version":"10.0.404","rollForward":"disable"}}
EOF
  cat > NuGet.Config <<'EOF'
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
  <fallbackPackageFolders><clear /></fallbackPackageFolders>
</configuration>
EOF
  dotnet restore "$project" --artifacts-path "$work/artifacts" --configfile "$work/NuGet.Config" \
    --source https://api.nuget.org/v3/index.json --packages "$NUGET_PACKAGES" \
    --no-http-cache --force --disable-build-servers -p:Configuration=Release \
    -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders= \
    -p:RestoreAdditionalProjectFallbackFolders= -p:DisableImplicitNuGetFallbackFolder=true "$@"
  dotnet build "$project" --artifacts-path "$work/artifacts" --configuration Release \
    --no-restore --disable-build-servers "$@"
  "${RUNTIME_DOTNET:-dotnet}" "$work/artifacts/bin/InterceptionProbe/release/InterceptionProbe.dll"
)

run_probe                     # 原版
run_probe -p:R5Sample=true    # 公开 R5
```

成功运行应退出 0，并输出十条 `case … PASS`。每条 `event` 带有用例和方法标识，`assembly` 行记录进程实际加载的程序集身份、路径、摘要和目标框架。两次运行的计时数值和异常标记会变化，异常标记应在同一调用的目标和调用方记录中保持一致。

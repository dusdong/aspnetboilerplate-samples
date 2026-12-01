# 默认计时拦截器验收

定向入口使用实际的 `InterceptionDemoApplicationModule` 和 Castle 容器，运行 INT-01 至 INT-05 的十个调用场景。它覆盖代理参与、同步返回、两种异步完成顺序及同步和异步异常传播。

| 组合 | MSBuild 参数 | 需要的共享运行时 |
| --- | --- | --- |
| 原版 | 省略 | .NET 与 ASP.NET Core 8.0 |
| R5 | `-p:R5Sample=true` | .NET 与 ASP.NET Core 10.0 |

使用 .NET SDK 10.0.404，从样例的 `aspnet-core` 目录执行下列 Bash 段。每组独立还原、构建和运行。任一步失败时，整段立即返回该步的非零退出码。若两组需要不同的运行时宿主，分别执行两次，每次只保留末尾对应的 `run_probe` 调用，并在首行用 `RUNTIME_DOTNET=/path/to/dotnet bash <<'BASH'` 指定该组的宿主。

```bash
bash <<'BASH'
set -e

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
BASH
```

验收时逐组核对 `case` 原始记录。每组的十个约定场景各应有且仅有一条 `PASS`，两组合计二十条。每组的 `summary` 应报告 `executed=10`、`passed=10`、`failed=0`。探针分别检查场景覆盖与断言结果，`coverage` 行列出漏跑、重复或未约定的场景标识。十个约定场景各执行一次且全部通过，探针才退出 `0`。[约定的场景标识](InterceptionProbe/Program.cs)

每条 `event` 带有用例和方法标识，`assembly` 行记录进程实际加载的程序集身份、路径、摘要和目标框架。两次运行的计时数值和异常标记会变化，异常标记应在同一调用的目标和调用方记录中保持一致。

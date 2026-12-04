# 默认计时拦截器验收

定向入口使用实际的 `InterceptionDemoApplicationModule` 和 Castle 容器，运行 INT-01 至 INT-05 的原十个场景、INT-08 并发隔离、INT-06 的两个取消场景和 INT-07 的审计、工作单元各两个场景。原十例覆盖代理参与、同步返回、两种异步完成顺序及同步和异步异常传播。

| 组合 | 依赖 | 共享运行时 |
| --- | --- | --- |
| 原版 | `net8.0`、ABP `9.0.0`，依赖来自 nuget.org | .NET 与 ASP.NET Core 8.0 |
| R5 | `net10.0`、`R5Sample=true`，两个 Core 直接引用 `[10.5.4]` | .NET 与 ASP.NET Core 10.0 |

公开验收的两次还原都只使用 nuget.org。先在当前目录匿名取得两份固定签后材料并核对独立 SHA-256，再运行下方还原段。两份材料均关联同批冻结清单 `6b9f93d3d7495f7c3783740034c2fa6c33734099f4024781c57f3b20875138a6`。 [固定材料与复验说明](https://github.com/dusdong/du.aspnetboilerplate/tree/cfb78d3f6dda8b209ad1f86193cfabb06c227a0f/docs/maintenance/r5-webhook-public-evidence)

```bash
set -e
signed="$(mktemp -d)"
base=https://api.github.com/repos/dusdong/du.aspnetboilerplate/contents/docs/maintenance/r5-webhook-public-evidence
ref=cfb78d3f6dda8b209ad1f86193cfabb06c227a0f
for evidence in verified-downloads.json package-evidence.json; do
  curl --fail --silent --show-error --location --retry 2 --connect-timeout 12 --max-time 30 \
    --header 'Accept: application/vnd.github.raw+json' \
    "$base/$evidence?ref=$ref" -o "$signed/$evidence"
done
(cd "$signed" && shasum -a 256 -c <<'SHA256'
ed808d98bde4e4933b361932e486ce1ceeb1f5d31cf082b40abe84ad194c6911  verified-downloads.json
c681ada0785365c4efd445bfccb71e06316771241f0ceb508c2e6d6648683e68  package-evidence.json
SHA256
)
```

如需复验本地候选，使用制备方交接的完整 `frozen-10.5.4` 目录。在 [Du ASP.NET Boilerplate 主仓](https://github.com/dusdong/du.aspnetboilerplate)的普通克隆根目录生成冻结源配置。路径使用绝对路径，配置目录需事先存在。其他包继续从 nuget.org 还原。

```bash
batch=/绝对路径/frozen-10.5.4
config=/绝对路径/interception-r5.NuGet.Config
sha=6b9f93d3d7495f7c3783740034c2fa6c33734099f4024781c57f3b20875138a6
PYTHONPATH="$PWD/eng" python3 -B - "$batch" "$config" "$sha" <<'PY'
from pathlib import Path
import sys

from r5_webhook_candidate import nuget_config
from r5_webhook_release_batch import verify_batch

batch, config = (Path(arg).resolve() for arg in sys.argv[1:3])
packages = verify_batch(batch, sys.argv[3])["packages"]
nuget_config(config, [
    (folder, batch / folder, [name for name, row in packages.items()
                              if Path(row["main"]["file"]).parts[0] == folder])
    for folder in ("candidates", "carry")
])
PY
```

用 .NET SDK 10.0.404 从 Samples 的 `InterceptionDemo/aspnet-core` 目录执行下方 Bash 段两次。第一次用 `original` 和新的 `PROBE_EVIDENCE` 目录。第二次把首行的 `original` 改为 `r5`，并为 `PROBE_EVIDENCE` 使用另一个新目录。公开复跑时两次均清除 `R5_NUGET_CONFIG`。仅复验本地候选时，为 R5 设置 `R5_NUGET_CONFIG` 指向上一步生成的配置。若 SDK 的 dotnet 宿主找不到 .NET 8 共享运行时，为原版另设 `RUNTIME_DOTNET` 指向可用的宿主。

```bash
bash -s -- original <<'BASH'
set -euo pipefail
project="$PWD/validation/InterceptionProbe/InterceptionProbe.csproj"
mkdir "${PROBE_EVIDENCE:?请为本次运行设置新的回执目录}"
evidence="$(cd "$PROBE_EVIDENCE" && pwd -P)"
work="$(mktemp -d "${TMPDIR:-/tmp}/interception-probe.XXXXXXXX")"
work="$(cd "$work" && pwd -P)"
trap 'rm -rf -- "$work"; test ! -e "$work"' EXIT
export NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache"
export NUGET_SCRATCH="$work/nuget-scratch" DOTNET_CLI_HOME="$work/dotnet-cli"
export NUGET_PLUGINS_CACHE_PATH="$work/plugins" DOTNET_ROLL_FORWARD=LatestPatch
runtime="${RUNTIME_DOTNET:-dotnet}"
args=()
case "$1" in
  original) ;;
  r5) args=(-p:R5Sample=true) ;;
  *) exit 2 ;;
esac

if [[ "$1" == r5 && -n "${R5_NUGET_CONFIG:-}" ]]; then
  cp "$R5_NUGET_CONFIG" "$evidence/NuGet.Config"
else
  cat > "$evidence/NuGet.Config" <<'XML'
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
  <fallbackPackageFolders><clear /></fallbackPackageFolders>
</configuration>
XML
fi

cd "$work"
printf '%s\n' '{"sdk":{"version":"10.0.404","rollForward":"disable"}}' > global.json
cp global.json "$evidence/"
for cache in "$NUGET_PACKAGES" "$NUGET_HTTP_CACHE_PATH" "$NUGET_PLUGINS_CACHE_PATH"; do
  test ! -e "$cache"
  printf 'empty\t%s\n' "$cache" >> "$evidence/cold-caches.tsv"
done

capture() {
  local stage="$1" status=0
  shift
  printf '%s\t%q' "$stage" "$PWD" >> "$evidence/commands.log"
  printf ' %q' "$@" >> "$evidence/commands.log"
  printf '\n' >> "$evidence/commands.log"
  "$@" > "$evidence/$stage.log" 2>&1 || status=$?
  printf '%s\t%s\n' "$stage" "$status" >> "$evidence/exits.tsv"
  return "$status"
}

capture sdk dotnet --info
capture runtimes "$runtime" --list-runtimes
capture restore dotnet restore "$project" --artifacts-path "$work/artifacts" \
  --configfile "$evidence/NuGet.Config" --packages "$NUGET_PACKAGES" \
  --no-http-cache --force --disable-build-servers -p:Configuration=Release \
  -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders= \
  -p:RestoreAdditionalProjectFallbackFolders= -p:DisableImplicitNuGetFallbackFolder=true \
  ${args[@]+"${args[@]}"}
capture build dotnet build "$project" --artifacts-path "$work/artifacts" --configuration Release \
  --no-restore --disable-build-servers ${args[@]+"${args[@]}"}
for graph in "$work"/artifacts/obj/*/project.assets.json; do
  name="$(basename "$(dirname "$graph")")"
  cp "$graph" "$evidence/$name.project.assets.json"
done
output="$work/artifacts/bin/InterceptionProbe/release"
cp "$output/InterceptionProbe.deps.json" "$output/InterceptionProbe.runtimeconfig.json" "$evidence/"
capture probe "$runtime" "$output/InterceptionProbe.dll"
BASH
```

验收时逐组核对 `probe.log` 的 `case` 原始记录。每组的十七个约定场景各应有且仅有一条 `PASS`，每组的 `summary` 应报告 `executed=17`、`passed=17`、`failed=0`。探针分别检查覆盖与断言结果，`coverage` 行列出漏跑、重复或未约定的场景标识。十七个约定场景各执行一次且全部通过，探针才退出 `0`。[约定的场景标识](InterceptionProbe/Program.cs)

保存两个入口各自的依赖图和 Release 依赖清单。R5 入口使用五个本轮维护包和四个沿用包。公开验收用 `verified-downloads.json` 的实际下载 SHA-256、`package-evidence.json` 的所选成员 SHA-256 对账，本地候选验收用冻结清单的版本和归档 SHA-256 对账。核对参照程序集和运行时 DLL 的包内成员、Release 输出与 `assembly` 行记录的实际核心路径和 SHA-256。命令结束前需要取证的缓存和 Release 实物可在 `capture probe` 后复制到独立回执目录，临时工作目录将在退出时回收。

每条 `event` 带有用例和方法标识。两次运行的计时数值和异常标记会变化，同一调用的异常标记应在目标和调用方记录中保持一致。

在 `INT-08-overlapping-generic-calls` 中，同一代理依次调用两次 `ReadAsync`，各自带有 `/A` 或 `/B` 标记。`both-entered` 记录四个待决任务。先释放 B 并读回 82，在 `B-returned-before-A` 核对 A 的原任务和代理任务仍待完成，再释放 A 并读回 41。各自的目标进入、后置动作起止、成功计时与调用方返回均须按约定顺序出现一次。

`INT-06-task-cancellation` 和 `INT-06-generic-cancellation` 分别调用 `ActAsync` 和 `ReadAsync`。各自以本次已请求取消的令牌取消原任务。`target-canceled` 应记录原任务为 `Canceled`、代理仍待完成。后置动作结束一次后，`caller-observed-cancellation` 应记录代理为 `Canceled`，异常为 `OperationCanceledException` 或其派生类型，`tokenMatches` 与 `tokenCanceled` 均为 `True`。核对每例有且仅有一次动作起止，成功计时事件为零。

`INT-07-audit-success` 和 `INT-07-audit-fault` 在同一真实代理的 `ReadAsync` 上分别验证成功和目标异常。探针仅在这两例允许匿名审计，记录型 `IAuditingStore` 接收经典 ABP 的实际写入。每例对照 `proxy-chain`、调用方结果、`audit-delta` 和 `audit-write`。两例均应新增一条 `InterceptionProbe.ProbeService.ReadAsync` 的审计记录，后置动作各开始和结束一次。成功时读回 1729，计时一次且记录无异常。失败时代理为 `Faulted`，计时为零，目标、调用方和审计记录中的异常类型与本次标记一致。

`INT-07-uow-success` 与 `INT-07-uow-fault` 通过同一专用服务的 `[UnitOfWork] ReadAsync` 观察工作单元生命周期。每例从空的调用方 `Current` 开始，在目标内记录活动实例类型并订阅其事件。成功时返回 1729，计时一次，触发 `Completed` 后 `Disposed`。异常时调用方收到本次标记的 `ProbeFault`，代理为 `Faulted`，计时零次，触发 `Failed` 后 `Disposed`。两例各有一次后置动作起止，调用后 `Current` 均为空。数据库实际提交与回滚另见双库样例 DB-05。

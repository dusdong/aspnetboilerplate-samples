#!/usr/bin/env bash
# 在独立目录构建原版、R5 和仅用于 B 的审计观察版 Host。
set -euo pipefail
sample=$(cd "$(dirname "$0")/.." && pwd)
dest=${1:?需要一个新建的构建目录}
mkdir "$dest"
dest=$(cd "$dest" && pwd)
cd "$dest"
dotnet new globaljson --sdk-version 10.0.404 --roll-forward disable >/dev/null
cat >NuGet.Config <<'XML'
<configuration><packageSources><clear/><add key="nuget.org" value="https://api.nuget.org/v3/index.json"/></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>
XML
for mode in original r5 observed; do
    for role in Migrator Web.Host; do
        if [[ "$mode" == observed && "$role" == Migrator ]]; then continue; fi
        entry=SimpleTaskSystem.$role
        dir="$dest/$mode-$role"
        mkdir -p "$dir/aspnet-core" "$dir/validation"
        # 只复制源码和项目资源，避免开发机旧产物参与构建。
        (cd "$sample/aspnet-core" && tar --exclude=bin --exclude=obj -cf - src) | (cd "$dir/aspnet-core" && tar -xf -)
        cp "$sample/validation/ObserveTaskAudit.cs" "$dir/validation/"
        cd "$dir/aspnet-core"
        flags=(-p:R5Sample=false)
        [[ "$mode" == original ]] || flags=(-p:R5Sample=true)
        [[ "$mode" != observed ]] || flags+=(-p:ObserveTaskAudit=true)
        project="src/$entry/$entry.csproj"
        # 可选地复用此前经 nuget.org 取得的对应包缓存。
        cache_mode=$mode
        [[ "$mode" != observed ]] || cache_mode=r5
        cache_key=STS_CACHE_${cache_mode}_${role//./_}
        export NUGET_PACKAGES="${!cache_key:-$dir/packages}"
        dotnet restore "$project" "${flags[@]}" --configfile "$dest/NuGet.Config" -p:NuGetAudit=false
        dotnet build "$project" "${flags[@]}" -c Release --no-restore
    done
done

# 默认计时拦截器验收

定向入口使用实际的 `InterceptionDemoApplicationModule` 和 Castle 容器，运行 INT-01 至 INT-05 的原十个场景、INT-08 并发隔离、INT-06 的两个取消场景和 INT-07 的审计、工作单元各两个场景。原十例覆盖代理参与、同步返回、两种异步完成顺序及同步和异步异常传播。

| 组合 | 依赖 | 共享运行时 |
| --- | --- | --- |
| 原版 | `net8.0`、ABP `9.0.0`，依赖来自 nuget.org | .NET 与 ASP.NET Core 8.0 |
| R5 | `net10.0`、`R5Sample=true`，两个 Core 直接引用 `[10.5.4]` | .NET 与 ASP.NET Core 10.0 |

从普通 Samples 克隆根目录执行下面的公开复跑命令。需要 Python 3.9+、curl、.NET SDK 10.0.404，以及表中两代 .NET 和 ASP.NET Core 共享运行时。若原版运行时在另一宿主下安装，设置 `RUNTIME_DOTNET` 指向其 dotnet 可执行文件。将路径参数换成本次新建的回执目录。

```bash
python3 -B InterceptionDemo/aspnet-core/validation/run-public.py ./interception-evidence
```

命令先运行原版，再运行公开 R5，分别用独立空缓存，从 nuget.org 还原并执行 Release 构建。R5 复用双库样例的固定提交原始文件地址与发行材料读取器，`r5/download-*.log` 记录 HTTP 状态及最终地址。命令匿名下载并校验两份固定签后材料、九个 Du 包的归档及所选 DLL 成员。复跑本地冻结候选时，用相同命令另加 `--local-batch /绝对路径/frozen-10.5.4`，由冻结清单生成本地源映射并核验包摘要。默认公开模式只使用 nuget.org。[固定签后材料](https://github.com/dusdong/du.aspnetboilerplate/tree/cfb78d3f6dda8b209ad1f86193cfabb06c227a0f/docs/maintenance/r5-webhook-public-evidence)

回执分为 `original/` 和 `r5/`。每侧的 `exits.tsv` 记录各阶段的退出码或 `skipped`，`probe.log` 保存调用事件、逐例判定、实载路径和 SHA-256，`release/` 保留实际运行的 DLL。`identity.json` 将目标框架、已通过场景、包内编译和运行时成员摘要与实载程序集关联。还原图、命令、SDK、运行时、构建及错误输出留在各侧目录内。探针依据检出版本的约定标识检查缺失、重复和断言失败。总命令在两侧均执行后写入 `summary.tsv`，两侧均通过才退出 0。可在已退出的回执中直接查看下列记录。

```bash
cat ./interception-evidence/summary.tsv
cat ./interception-evidence/{original,r5}/exits.tsv
```

每条 `event` 带有用例和方法标识。两次运行的计时数值和异常标记会变化，同一调用的异常标记应在目标和调用方记录中保持一致。

在 `INT-08-overlapping-generic-calls` 中，同一代理依次调用两次 `ReadAsync`，各自带有 `/A` 或 `/B` 标记。`both-entered` 记录四个待决任务。先释放 B 并读回 82，在 `B-returned-before-A` 核对 A 的原任务和代理任务仍待完成，再释放 A 并读回 41。各自的目标进入、后置动作起止、成功计时与调用方返回均须按约定顺序出现一次。

`INT-06-task-cancellation` 和 `INT-06-generic-cancellation` 分别调用 `ActAsync` 和 `ReadAsync`。各自以本次已请求取消的令牌取消原任务。`target-canceled` 应记录原任务为 `Canceled`、代理仍待完成。后置动作结束一次后，`caller-observed-cancellation` 应记录代理为 `Canceled`，异常为 `OperationCanceledException` 或其派生类型，`tokenMatches` 与 `tokenCanceled` 均为 `True`。核对每例有且仅有一次动作起止，成功计时事件为零。

`INT-07-audit-success` 和 `INT-07-audit-fault` 在同一真实代理的 `ReadAsync` 上分别验证成功和目标异常。探针仅在这两例允许匿名审计，记录型 `IAuditingStore` 接收经典 ABP 的实际写入。每例对照 `proxy-chain`、调用方结果、`audit-delta` 和 `audit-write`。两例均应新增一条 `InterceptionProbe.ProbeService.ReadAsync` 的审计记录，后置动作各开始和结束一次。成功时读回 1729，计时一次且记录无异常。失败时代理为 `Faulted`，计时为零，目标、调用方和审计记录中的异常类型与本次标记一致。

`INT-07-uow-success` 与 `INT-07-uow-fault` 通过同一专用服务的 `[UnitOfWork] ReadAsync` 观察工作单元生命周期。每例从空的调用方 `Current` 开始，在目标内记录活动实例类型并订阅其事件。成功时返回 1729，计时一次，触发 `Completed` 后 `Disposed`。异常时调用方收到本次标记的 `ProbeFault`，代理为 `Faulted`，计时零次，触发 `Failed` 后 `Disposed`。两例各有一次后置动作起止，调用后 `Current` 均为空。数据库实际提交与回滚另见双库样例 DB-05。

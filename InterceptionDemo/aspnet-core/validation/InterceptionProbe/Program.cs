using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Abp;
using Abp.Auditing;
using Abp.Dependency;
using Abp.Domain.Uow;
using Castle.Core.Logging;
using Castle.DynamicProxy;
using Castle.MicroKernel.Registration;
using InterceptionDemo;
using InterceptionDemo.Interceptors;
using InterceptionProbe;

Console.WriteLine($"environment\t{RuntimeInformation.FrameworkDescription}\t{RuntimeInformation.OSDescription}\t{RuntimeInformation.ProcessArchitecture}");
var calls = new ProbeCalls();
// 独立核对约定场景标识与本次调度的实际记录。
var expectedCases = new HashSet<string>(StringComparer.Ordinal)
{
    "INT-01-target",
    "INT-01-plain",
    "INT-02-sync-return",
    "INT-03-task-target-first",
    "INT-03-task-action-first",
    "INT-04-generic-target-first",
    "INT-04-generic-action-first",
    "INT-05-sync-fault",
    "INT-05-task-fault",
    "INT-05-generic-fault",
    "INT-08-overlapping-generic-calls",
    "INT-06-task-cancellation",
    "INT-06-generic-cancellation",
    "INT-07-audit-success",
    "INT-07-audit-fault",
    "INT-07-uow-success",
    "INT-07-uow-fault"
};
var caseRuns = new Dictionary<string, int>(StringComparer.Ordinal);
var passed = 0;
var failed = 0;
var hostFailed = false;

try
{
    using var ioc = new IocManager();
    var auditStore = new RecordingAuditingStore();
    ioc.IocContainer.Register(
        Component.For<ILogger>().Instance(new ProbeLogger(calls)),
        Component.For<IAuditingStore>().Instance(auditStore));
    using var bootstrapper = AbpBootstrapper.Create<InterceptionProbeModule>(options => options.IocManager = ioc);
    bootstrapper.Initialize();

    ioc.IocContainer.Register(
        Component.For<ProbeCalls>().Instance(calls),
        Component.For<IProbeService>().ImplementedBy<ProbeService>(),
        Component.For<IUnitOfWorkProbeService>().ImplementedBy<UnitOfWorkProbeService>(),
        Component.For<PlainService>());

    using var target = ioc.ResolveAsDisposable<IProbeService>();
    using var plain = ioc.ResolveAsDisposable<PlainService>();

    await Run("INT-01-target", nameof(IProbeService.Read), trace =>
    {
        var chain = InterceptorTypes(target.Object);
        trace.Add("proxy-chain", string.Join(", ", chain.Select(type => type.ToString())));
        Check(chain.Count(type => type == typeof(AbpAsyncDeterminationInterceptor<MeasureDurationWithPostAsyncActionInterceptor>)) == 1,
            "目标代理需要恰好一个默认计时拦截器。");
        VerifySynchronousSuccess(trace, target.Object.Read, intercepted: true);
        return Task.CompletedTask;
    });

    await Run("INT-01-plain", nameof(PlainService.Read), trace =>
    {
        var chain = InterceptorTypes(plain.Object);
        trace.Add("proxy-chain", chain.Length == 0 ? "(empty)" : string.Join(", ", chain.Select(type => type.ToString())));
        Check(!chain.Contains(typeof(AbpAsyncDeterminationInterceptor<MeasureDurationWithPostAsyncActionInterceptor>)),
            "普通服务代理链中出现了默认计时拦截器。");
        VerifySynchronousSuccess(trace, plain.Object.Read, intercepted: false);
        return Task.CompletedTask;
    });

    await Run("INT-02-sync-return", nameof(IProbeService.Read), trace =>
    {
        VerifySynchronousSuccess(trace, target.Object.Read, intercepted: true);
        return Task.CompletedTask;
    });

    await Run("INT-03-task-target-first", nameof(IProbeService.ActAsync),
        trace => VerifyTask(trace, target.Object.ActAsync, Completion.TargetFirst));
    await Run("INT-03-task-action-first", nameof(IProbeService.ActAsync),
        trace => VerifyTask(trace, target.Object.ActAsync, Completion.ActionFirst));
    await Run("INT-04-generic-target-first", nameof(IProbeService.ReadAsync),
        trace => VerifyGenericTask(trace, target.Object.ReadAsync, Completion.TargetFirst));
    await Run("INT-04-generic-action-first", nameof(IProbeService.ReadAsync),
        trace => VerifyGenericTask(trace, target.Object.ReadAsync, Completion.ActionFirst));

    await Run("INT-05-sync-fault", nameof(IProbeService.Fail), trace =>
    {
        trace.Fault = NewFault(trace);
        var fault = CaptureFault(target.Object.Fail);
        VerifyFault(trace.Fault, fault);
        trace.Add("caller-threw", FaultDetail(fault));
        trace.Expect("target-start", "target-throw", "caller-threw");
        return Task.CompletedTask;
    });

    await Run("INT-05-task-fault", nameof(IProbeService.ActAsync),
        trace => VerifyTask(trace, target.Object.ActAsync, Completion.TargetFault));
    await Run("INT-05-generic-fault", nameof(IProbeService.ReadAsync),
        trace => VerifyGenericTask(trace, target.Object.ReadAsync, Completion.TargetFault));
    await Run("INT-08-overlapping-generic-calls", nameof(IProbeService.ReadAsync),
        trace => VerifyOverlappingCalls(trace, target.Object.ReadAsync));
    await Run("INT-06-task-cancellation", nameof(IProbeService.ActAsync),
        trace => VerifyTask(trace, target.Object.ActAsync, Completion.TargetCanceled));
    await Run("INT-06-generic-cancellation", nameof(IProbeService.ReadAsync),
        trace => VerifyGenericTask(trace, target.Object.ReadAsync, Completion.TargetCanceled));

    using var auditing = ioc.ResolveAsDisposable<IAuditingConfiguration>();
    Check(auditStore.Writes.IsEmpty, "启用 INT-07 前，既有场景应无审计写入。");
    try
    {
        auditing.Object.IsEnabledForAnonymousUsers = true;
        await Run("INT-07-audit-success", nameof(IProbeService.ReadAsync),
            trace => VerifyAuditedCall(trace, target.Object, auditStore, Completion.TargetFirst));
        await Run("INT-07-audit-fault", nameof(IProbeService.ReadAsync),
            trace => VerifyAuditedCall(trace, target.Object, auditStore, Completion.TargetFault));
    }
    finally
    {
        auditing.Object.IsEnabledForAnonymousUsers = false;
    }

    using var uowTarget = ioc.ResolveAsDisposable<IUnitOfWorkProbeService>();
    using var uowManager = ioc.ResolveAsDisposable<IUnitOfWorkManager>();
    await Run("INT-07-uow-success", nameof(IUnitOfWorkProbeService.ReadAsync),
        trace => VerifyUnitOfWorkCall(trace, uowTarget.Object, uowManager.Object, failTarget: false));
    await Run("INT-07-uow-fault", nameof(IUnitOfWorkProbeService.ReadAsync),
        trace => VerifyUnitOfWorkCall(trace, uowTarget.Object, uowManager.Object, failTarget: true));
}
catch (Exception exception)
{
    Console.Error.WriteLine($"host-failure\t{exception}");
    hostFailed = true;
}
finally
{
    foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies()
                 .Where(assembly => !assembly.IsDynamic &&
                     (assembly.GetName().Name is { } name &&
                      (name == "Abp" || name.StartsWith("Abp.", StringComparison.Ordinal) ||
                       name.StartsWith("Castle.", StringComparison.Ordinal) ||
                       name.StartsWith("AutoMapper", StringComparison.Ordinal) ||
                       name.StartsWith("InterceptionDemo.", StringComparison.Ordinal) ||
                       name == "InterceptionProbe")))
                 .OrderBy(assembly => assembly.FullName, StringComparer.Ordinal))
    {
        using var file = File.OpenRead(assembly.Location);
        var hash = Convert.ToHexString(SHA256.HashData(file)).ToLowerInvariant();
        Console.WriteLine($"assembly\t{assembly.FullName}\t{assembly.Location}\t{hash}\t{assembly.GetCustomAttribute<System.Runtime.Versioning.TargetFrameworkAttribute>()?.FrameworkName}");
    }
}

var coverageComplete = true;
foreach (var id in expectedCases.Where(id => !caseRuns.ContainsKey(id)))
{
    Console.Error.WriteLine($"coverage\tmissing\t{id}");
    coverageComplete = false;
}

foreach (var (id, count) in caseRuns)
{
    if (count > 1)
    {
        Console.Error.WriteLine($"coverage\tduplicate\t{id}\tcount={count}");
        coverageComplete = false;
    }

    if (!expectedCases.Contains(id))
    {
        Console.Error.WriteLine($"coverage\tunexpected\t{id}");
        coverageComplete = false;
    }
}

Console.WriteLine($"summary\tpassed={passed}\tfailed={failed}\texecuted={caseRuns.Values.Sum()}");
return !hostFailed && coverageComplete && failed == 0 ? 0 : 1;

async Task Run(string id, string method, Func<CallTrace, Task> test)
{
    var trace = new CallTrace(id, method);
    calls.Current = trace;
    caseRuns[id] = caseRuns.GetValueOrDefault(id) + 1;
    try
    {
        await test(trace);
        Console.WriteLine($"case\t{id}\tPASS");
        passed++;
    }
    catch (Exception exception)
    {
        failed++;
        Console.Error.WriteLine($"case\t{id}\tFAIL\t{exception}");
    }
    finally
    {
        calls.Current = null;
    }
}

static Type[] InterceptorTypes(object service) =>
    service is IProxyTargetAccessor proxy
        ? proxy.GetInterceptors().Select(interceptor => interceptor.GetType()).ToArray()
        : [];

static void VerifySynchronousSuccess(CallTrace trace, Func<int> invoke, bool intercepted)
{
    var result = invoke();
    trace.Add("caller-return", result.ToString());
    Check(result == ProbeService.ExpectedValue, "同步调用没有返回目标值。");
    if (intercepted)
        trace.Expect("target-start", "target-return", "timing", "caller-return");
    else
        trace.Expect("target-start", "target-return", "caller-return");
}

static Task VerifyTask(CallTrace trace, Func<Task> invoke, Completion completion)
{
    var source = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    return VerifyAsync(trace, invoke, source.Task, source.SetResult, source.SetException, source.SetCanceled, completion);
}

static Task VerifyGenericTask(CallTrace trace, Func<Task<int>> invoke, Completion completion)
{
    var source = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
    return VerifyAsync(trace, invoke, source.Task, () => source.SetResult(ProbeService.ExpectedValue),
        source.SetException, source.SetCanceled, completion, async proxy => await (Task<int>)proxy);
}

async Task VerifyOverlappingCalls(CallTrace scenario, Func<Task<int>> invoke)
{
    // 两个调用共用已绑定的代理方法，各自控制原任务与后置动作的延续。
    ConcurrentCall Start(string marker, int expectedValue)
    {
        var source = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
        var trace = new CallTrace($"{scenario.Id}/{marker}", scenario.Method) { Original = source.Task };
        var context = new ControlledContext();
        calls.Current = trace;
        var proxy = context.Invoke(invoke);
        trace.Add("caller-received-task", $"original={source.Task.Status}, proxy={proxy.Status}");
        trace.Expect("target-start", "action-start", "caller-received-task");
        Check(!ReferenceEquals(source.Task, proxy), $"{trace.Id} 应取得独立的代理任务。");
        return new ConcurrentCall(trace, source, proxy, context, expectedValue);
    }

    static async Task<int> Finish(ConcurrentCall call, int targetValue)
    {
        call.Source.SetResult(targetValue);
        call.Trace.Add("target-terminal", $"original={call.Source.Task.Status}, value={targetValue}");
        Check(!call.Proxy.IsCompleted, $"{call.Trace.Id} 的代理任务应等待本次后置动作。");
        await call.Context.DispatchUntilAsync(call.Proxy);
        var actual = await call.Proxy;
        call.Trace.Add("caller-completed", $"proxy={call.Proxy.Status}, value={actual}");
        Check(actual == call.ExpectedValue, $"{call.Trace.Id} 预期返回 {call.ExpectedValue}，实得 {actual}。");
        call.Trace.Expect("target-start", "action-start", "caller-received-task", "target-terminal",
            "action-end", "timing", "caller-completed");
        return actual;
    }

    var a = Start("A", expectedValue: 41);
    var b = Start("B", expectedValue: 82);
    calls.Current = scenario;
    scenario.Add("both-entered", $"A.original={a.Source.Task.Status}, A.proxy={a.Proxy.Status}, " +
        $"B.original={b.Source.Task.Status}, B.proxy={b.Proxy.Status}");
    Check(!a.Source.Task.IsCompleted && !a.Proxy.IsCompleted && !b.Source.Task.IsCompleted && !b.Proxy.IsCompleted,
        "A、B 进入目标后，四个任务都应待完成。");

    var resultB = await Finish(b, targetValue: 82);
    scenario.Add("B-returned-before-A", $"B.value={resultB}, A.original={a.Source.Task.Status}, A.proxy={a.Proxy.Status}");
    Check(!a.Source.Task.IsCompleted && !a.Proxy.IsCompleted, "读回 B 时 A 的原任务和代理任务都应待完成。");
    a.Trace.Expect("target-start", "action-start", "caller-received-task");
    await Finish(a, targetValue: 41);
}

static async Task VerifyAuditedCall(CallTrace trace, IProbeService target, RecordingAuditingStore store, Completion completion)
{
    var chain = InterceptorTypes(target);
    trace.Add("proxy-chain", string.Join(", ", chain.Select(type => type.ToString())));
    // 经典 ABP 的 AuditingInterceptor 为内部类型，从实载 Abp 程序集取得代理适配器的类型参数。
    var auditInterceptor = typeof(IAuditingStore).Assembly.GetType("Abp.Auditing.AuditingInterceptor", throwOnError: true)!;
    var auditAdapter = typeof(AbpAsyncDeterminationInterceptor<>).MakeGenericType(auditInterceptor);
    Check(chain.Count(type => type == auditAdapter) == 1 &&
          chain.Count(type => type == typeof(AbpAsyncDeterminationInterceptor<MeasureDurationWithPostAsyncActionInterceptor>)) == 1,
        "目标代理应各包含一个审计和默认计时拦截器。");

    var before = store.Writes.Count;
    await VerifyGenericTask(trace, target.ReadAsync, completion);
    var writes = store.Writes.ToArray();
    var added = writes[before..];
    trace.Add("audit-delta", $"before={before}, after={writes.Length}, added={added.Length}");
    foreach (var (operation, info) in added)
    {
        trace.Add("audit-write", $"operation={operation}, service={info.ServiceName}, method={info.MethodName}, " +
            $"exception={(info.Exception is null ? "(null)" : FaultDetail(info.Exception))}");
    }

    Check(added.Length == 1, $"本次调用应新增一条审计记录，实得 {added.Length} 条。");
    var record = added[0].Info;
    Check(record.ServiceName == typeof(ProbeService).FullName && record.MethodName == trace.Method, "审计记录的服务或方法不符。");
    if (completion == Completion.TargetFault)
    {
        Check(record.Exception is not null, "目标异常未进入审计记录。");
        VerifyFault(trace.Fault!, record.Exception!);
    }
    else
        Check(record.Exception is null, "成功调用的审计记录应无异常。");
}

static async Task VerifyUnitOfWorkCall(CallTrace trace, IUnitOfWorkProbeService target, IUnitOfWorkManager manager, bool failTarget)
{
    var chain = InterceptorTypes(target);
    trace.Add("proxy-chain", string.Join(", ", chain.Select(type => type.ToString())));
    var before = manager.Current;
    trace.Add("caller-before", $"current={before?.GetType().FullName ?? "(null)"}");
    Check(before is null, "调用前应无外层工作单元。");

    var source = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
    trace.Original = source.Task;
    var context = new ControlledContext();
    var proxy = context.Invoke(target.ReadAsync);
    trace.Add("caller-received-task", $"original={source.Task.Status}, proxy={proxy.Status}");
    Check(!ReferenceEquals(proxy, source.Task) && !proxy.IsCompleted, "调用方应取得待完成的代理任务。");

    var fault = failTarget ? NewFault(trace) : null;
    if (fault is null)
    {
        source.SetResult(ProbeService.ExpectedValue);
        trace.Add("target-terminal", $"{source.Task.Status}, value={source.Task.Result}");
    }
    else
    {
        source.SetException(fault);
        trace.Add("target-terminal", $"{source.Task.Status}, {FaultDetail(fault)}");
    }

    await context.DispatchUntilAsync(proxy);
    if (fault is null)
    {
        var value = await proxy;
        trace.Add("caller-completed", $"proxy={proxy.Status}, value={value}");
        Check(value == ProbeService.ExpectedValue, "调用方没有读回原任务的值。");
    }
    else
    {
        var observed = await CaptureFaultAsync(proxy, async task => await (Task<int>)task);
        trace.Add("caller-faulted", $"proxy={proxy.Status}, {FaultDetail(observed)}");
        VerifyFault(fault, observed);
        Check(proxy.IsFaulted, "代理任务应进入 Faulted。");
    }

    var after = manager.Current;
    trace.Add("caller-after", $"current={after?.GetType().FullName ?? "(null)"}");
    Check(after is null, "调用结束后环境中仍有工作单元。");
    if (fault is null)
        trace.Expect("caller-before", "target-start", "uow-active", "action-start", "caller-received-task", "target-terminal",
            "action-end", "timing", "uow-completed", "uow-disposed", "caller-completed", "caller-after");
    else
        trace.Expect("caller-before", "target-start", "uow-active", "action-start", "caller-received-task", "target-terminal",
            "action-end", "uow-failed", "uow-disposed", "caller-faulted", "caller-after");
}

static async Task VerifyAsync(CallTrace trace, Func<Task> invoke, Task original, Action complete,
    Action<Exception> fault, Action<CancellationToken> cancel, Completion completion, Func<Task, Task<int>>? readResult = null)
{
    trace.Original = original;
    var context = new ControlledContext();
    var proxy = context.Invoke(invoke);
    trace.Add("caller-received-task", $"original={original.Status}, proxy={proxy.Status}");
    Check(!ReferenceEquals(original, proxy) && !original.IsCompleted && !proxy.IsCompleted,
        "调用方应先取得独立、待完成的代理任务。");
    trace.Expect("target-start", "action-start", "caller-received-task");

    if (completion == Completion.TargetCanceled)
    {
        using var cancellation = new CancellationTokenSource();
        cancellation.Cancel();
        cancel(cancellation.Token);
        trace.Add("target-canceled", $"original={original.Status}, proxy={proxy.Status}, requested={cancellation.IsCancellationRequested}");
        Check(original.IsCanceled && !proxy.IsCompleted, "目标取消后，代理应继续等待后置动作。");
        trace.Expect("target-start", "action-start", "caller-received-task", "target-canceled");

        await context.DispatchUntilAsync(proxy);
        var observed = await CaptureFaultAsync(proxy, readResult);
        var canceled = observed as OperationCanceledException;
        var tokenMatches = canceled?.CancellationToken == cancellation.Token;
        trace.Add("caller-observed-cancellation", $"proxy={proxy.Status}, exception={observed.GetType().FullName}, " +
            $"tokenMatches={tokenMatches}, tokenCanceled={canceled?.CancellationToken.IsCancellationRequested}");
        Check(proxy.IsCanceled && canceled is not null, "调用方应从已取消的代理任务收到取消异常。");
        Check(tokenMatches, "调用方取消异常的令牌与本次目标取消令牌不符。");
        trace.Expect("target-start", "action-start", "caller-received-task", "target-canceled",
            "action-end", "caller-observed-cancellation");
        return;
    }

    if (completion == Completion.ActionFirst)
    {
        await context.DispatchUntilAsync(trace.ActionEnded.Task);
        trace.Add("caller-observed-action-only", $"original={original.Status}, proxy={proxy.Status}");
        Check(!original.IsCompleted && !proxy.IsCompleted, "只有附加动作结束时，代理任务应继续等待。");
        trace.Expect("target-start", "action-start", "caller-received-task", "action-end", "caller-observed-action-only");
    }

    var expectedFault = completion == Completion.TargetFault ? NewFault(trace) : null;
    if (expectedFault is null)
        complete();
    else
    {
        trace.Fault = expectedFault;
        fault(expectedFault);
    }

    Check(original.Status == (expectedFault is null ? TaskStatus.RanToCompletion : TaskStatus.Faulted),
        "原任务没有到达预期终态。");
    if (expectedFault is not null)
    {
        var originalFault = original.Exception!.InnerException!;
        trace.Add("target-terminal", $"{original.Status}, {FaultDetail(originalFault)}");
        VerifyFault(expectedFault, originalFault);
    }
    else if (original is Task<int> originalResult)
    {
        trace.Add("target-terminal", $"{original.Status}, value={originalResult.Result}");
        Check(originalResult.Result == ProbeService.ExpectedValue, "原任务没有返回指定值。");
    }
    else
        trace.Add("target-terminal", $"{original.Status}, value=(void)");

    if (completion != Completion.ActionFirst)
    {
        trace.Add("caller-observed-target-only", $"original={original.Status}, proxy={proxy.Status}");
        Check(!proxy.IsCompleted, "只有原任务结束时，代理任务应继续等待。");
        trace.Expect("target-start", "action-start", "caller-received-task", "target-terminal", "caller-observed-target-only");
        await context.DispatchUntilAsync(trace.ActionEnded.Task);
    }

    await context.DispatchUntilAsync(proxy);
    if (expectedFault is not null)
    {
        var observed = await CaptureFaultAsync(proxy, readResult);
        trace.Add("caller-faulted", $"proxy={proxy.Status}, {FaultDetail(observed)}");
        VerifyFault(expectedFault, observed);
        Check(proxy.Status == TaskStatus.Faulted, "代理任务的终态应为 Faulted。");
        trace.Expect("target-start", "action-start", "caller-received-task", "target-terminal",
            "caller-observed-target-only", "action-end", "caller-faulted");
        return;
    }

    await proxy;
    int? result = readResult is null ? null : await readResult(proxy);
    trace.Add("caller-completed", $"proxy={proxy.Status}, value={result?.ToString() ?? "(void)"}");
    Check(proxy.Status == TaskStatus.RanToCompletion, "代理任务的终态应为 RanToCompletion。");
    Check(readResult is null || result == ProbeService.ExpectedValue, "泛型代理任务没有返回目标值。");
    if (completion == Completion.ActionFirst)
        trace.Expect("target-start", "action-start", "caller-received-task", "action-end",
            "caller-observed-action-only", "target-terminal", "timing", "caller-completed");
    else
        trace.Expect("target-start", "action-start", "caller-received-task", "target-terminal",
            "caller-observed-target-only", "action-end", "timing", "caller-completed");
}

static Exception CaptureFault(Func<int> invoke)
{
    try
    {
        invoke();
    }
    catch (Exception exception)
    {
        return exception;
    }

    throw new InvalidOperationException("同步代理调用返回了结果。");
}

static async Task<Exception> CaptureFaultAsync(Task proxy, Func<Task, Task<int>>? readResult)
{
    try
    {
        if (readResult is null)
            await proxy;
        else
            await readResult(proxy);
    }
    catch (Exception exception)
    {
        return exception;
    }

    throw new InvalidOperationException("异步代理调用返回了成功结果。");
}

static ProbeFault NewFault(CallTrace trace) => new($"{trace.Id}/{Guid.NewGuid():N}");
static string FaultDetail(Exception exception) => $"{exception.GetType().FullName}, {exception.Message}";

static void VerifyFault(Exception expected, Exception observed) =>
    Check(expected.GetType() == observed.GetType() && expected.Message == observed.Message,
        $"异常类型或标记不一致。发出 {FaultDetail(expected)}，收到 {FaultDetail(observed)}。");

static void Check(bool condition, string message)
{
    if (!condition)
        throw new InvalidOperationException(message);
}

enum Completion
{
    TargetFirst,
    ActionFirst,
    TargetFault,
    TargetCanceled
}

record ConcurrentCall(CallTrace Trace, TaskCompletionSource<int> Source, Task<int> Proxy, ControlledContext Context, int ExpectedValue);

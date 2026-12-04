using System.Collections.Concurrent;
using System.Threading.Channels;
using Abp.Application.Services;
using Abp.Auditing;
using Abp.Domain.Uow;
using Abp.Modules;
using Castle.Core.Logging;

namespace InterceptionProbe;

[DependsOn(typeof(InterceptionDemo.InterceptionDemoApplicationModule))]
public class InterceptionProbeModule : AbpModule
{
    public override void PreInitialize()
    {
        Configuration.BackgroundJobs.IsJobExecutionEnabled = false;
        Configuration.Auditing.IsEnabledForAnonymousUsers = false;
    }
}

public interface IProbeService : IApplicationService
{
    int Read();
    Task ActAsync();
    Task<int> ReadAsync();
    int Fail();
}

[UnitOfWork(IsDisabled = true)]
public class ProbeService(ProbeCalls calls) : IProbeService
{
    public const int ExpectedValue = 1729;

    public int Read()
    {
        var trace = calls.Active;
        trace.Add("target-start");
        trace.Add("target-return", ExpectedValue.ToString());
        return ExpectedValue;
    }

    public Task ActAsync()
    {
        var trace = calls.Active;
        trace.Add("target-start");
        return trace.Original!;
    }

    public Task<int> ReadAsync()
    {
        var trace = calls.Active;
        trace.Add("target-start");
        return (Task<int>)trace.Original!;
    }

    public int Fail()
    {
        var trace = calls.Active;
        trace.Add("target-start");
        var fault = trace.Fault!;
        trace.Add("target-throw", $"{fault.GetType().FullName}, {fault.Message}");
        throw fault;
    }
}

public interface IUnitOfWorkProbeService : IApplicationService
{
    Task<int> ReadAsync();
}

public class UnitOfWorkProbeService(ProbeCalls calls, IUnitOfWorkManager manager) : IUnitOfWorkProbeService
{
    [UnitOfWork]
    public Task<int> ReadAsync()
    {
        var trace = calls.Active;
        trace.Add("target-start");
        var current = manager.Current;
        trace.Add(current is { IsDisposed: false } ? "uow-active" : "uow-missing",
            $"type={current?.GetType().FullName ?? "(null)"}, disposed={current?.IsDisposed}");
        if (current is not null)
        {
            current.Completed += (_, _) => trace.Add("uow-completed");
            current.Failed += (_, _) => trace.Add("uow-failed");
            current.Disposed += (_, _) => trace.Add("uow-disposed");
        }
        return (Task<int>)trace.Original!;
    }
}

public class PlainService(ProbeCalls calls)
{
    public int Read()
    {
        var trace = calls.Active;
        trace.Add("target-start");
        trace.Add("target-return", ProbeService.ExpectedValue.ToString());
        return ProbeService.ExpectedValue;
    }
}

public sealed class ProbeFault(string marker) : Exception(marker);

internal sealed class RecordingAuditingStore : IAuditingStore
{
    public ConcurrentQueue<(string Operation, AuditInfo Info)> Writes { get; } = new();

    public void Save(AuditInfo auditInfo) => Writes.Enqueue((nameof(Save), auditInfo));

    public Task SaveAsync(AuditInfo auditInfo)
    {
        Writes.Enqueue((nameof(SaveAsync), auditInfo));
        return Task.CompletedTask;
    }
}

public sealed class ProbeCalls
{
    private readonly AsyncLocal<CallTrace?> _current = new();

    internal CallTrace? Current
    {
        get => _current.Value;
        set => _current.Value = value;
    }

    internal CallTrace Active => Current ?? throw new InvalidOperationException("缺少当前调用记录。");
}

internal sealed class CallTrace(string id, string method)
{
    private readonly ConcurrentQueue<string> _events = new();

    public string Id { get; } = id;
    public string Method { get; } = method;
    public Task? Original { get; set; }
    public ProbeFault? Fault { get; set; }
    public TaskCompletionSource ActionEnded { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

    public void Add(string kind, string detail = "")
    {
        Console.WriteLine($"event\t{Id}\t{Method}\t{kind}\t{detail}");
        if (kind != "proxy-chain")
            _events.Enqueue(kind);
    }

    public void Expect(params string[] expected)
    {
        var observed = _events.ToArray();
        if (!expected.SequenceEqual(observed))
            throw new InvalidOperationException($"事件序列不符。预期 [{string.Join(", ", expected)}]，实测 [{string.Join(", ", observed)}]。");
    }
}

internal sealed class ProbeLogger : LevelFilteredLogger
{
    private const string Start = "Waiting after method execution for ";
    private const string End = "Waited after method execution for ";
    private const string Timing = "MeasureDurationWithPostAsyncActionInterceptor: ";
    private readonly ProbeCalls _calls;

    public ProbeLogger(ProbeCalls calls)
    {
        _calls = calls;
        Level = LoggerLevel.Info;
    }

    public override ILogger CreateChildLogger(string loggerName) => this;

    protected override void Log(LoggerLevel level, string loggerName, string message, Exception exception)
    {
        var trace = _calls.Current;
        if (trace is null)
            return;

        if (message.StartsWith(Start, StringComparison.Ordinal))
            trace.Add(message == Start + trace.Method ? "action-start" : "unexpected-action-start", message);
        else if (message.StartsWith(End, StringComparison.Ordinal))
        {
            trace.Add(message == End + trace.Method ? "action-end" : "unexpected-action-end", message);
            trace.ActionEnded.TrySetResult();
        }
        else if (message.StartsWith(Timing, StringComparison.Ordinal))
            trace.Add(message.StartsWith(Timing + trace.Method + " executed in ", StringComparison.Ordinal) &&
                message.EndsWith(" milliseconds.", StringComparison.Ordinal) ? "timing" : "unexpected-timing", message);
    }
}

internal sealed class ControlledContext : SynchronizationContext
{
    private readonly Channel<(SendOrPostCallback Callback, object? State)> _queue =
        Channel.CreateUnbounded<(SendOrPostCallback, object?)>();

    public override void Post(SendOrPostCallback callback, object? state) =>
        _queue.Writer.TryWrite((callback, state));

    public T Invoke<T>(Func<T> invoke)
    {
        var previous = Current;
        SetSynchronizationContext(this);
        try
        {
            return invoke();
        }
        finally
        {
            SetSynchronizationContext(previous);
        }
    }

    // 调度实际异步延续。超时只约束验收挂起，执行顺序由原任务和日志事件决定。
    public async Task DispatchUntilAsync(Task signal)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        try
        {
            while (!signal.IsCompleted)
            {
                var pending = _queue.Reader.WaitToReadAsync(timeout.Token).AsTask();
                if (await Task.WhenAny(signal, pending) == signal)
                    break;

                await pending;
                if (_queue.Reader.TryRead(out var continuation))
                {
                    Invoke(() =>
                    {
                        continuation.Callback(continuation.State);
                        return true;
                    });
                }
            }
        }
        finally
        {
            await timeout.CancelAsync();
        }
    }
}

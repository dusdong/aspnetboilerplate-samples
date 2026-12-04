using System;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using Abp.Auditing;
using Abp.Configuration.Startup;
using Abp.Domain.Repositories;

namespace SimpleTaskSystem.Web.Host.Startup
{
    public partial class SimpleTaskSystemWebHostModule
    {
        public override void PreInitialize()
        {
            Configuration.ReplaceService<IAuditingStore, ObservedTaskAuditingStore>(Abp.Dependency.DependencyLifeStyle.Transient);
        }
    }

    public class ObservedTaskAuditingStore : AuditingStore
    {
        public ObservedTaskAuditingStore(IRepository<AuditLog, long> logs) : base(logs) { }

        private static void Record(AuditInfo info)
        {
            var marker = Environment.GetEnvironmentVariable("STS_AUDIT_MARKER");
            if (!string.IsNullOrEmpty(marker) && info.ServiceName == "SimpleTaskSystem.Tasks.TaskAppService"
                && info.MethodName == "CreateTask" && info.Parameters?.Contains(marker) == true)
            {
                var entry = new { info.ServiceName, info.MethodName, info.TenantId, info.UserId, info.Parameters };
                File.AppendAllText(Environment.GetEnvironmentVariable("STS_AUDIT_OUTPUT"),
                    JsonSerializer.Serialize(entry) + Environment.NewLine);
            }
        }

        public override void Save(AuditInfo info)
        {
            Record(info);
            base.Save(info);
        }

        public override Task SaveAsync(AuditInfo info)
        {
            Record(info);
            return base.SaveAsync(info);
        }
    }
}

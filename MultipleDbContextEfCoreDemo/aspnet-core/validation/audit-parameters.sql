SET NOCOUNT ON;
SELECT CONCAT('COLUMN|', DB_NAME(), '|', TYPE_NAME(user_type_id), '|', max_length)
FROM sys.columns WHERE object_id = OBJECT_ID(N'dbo.AbpAuditLogs') AND name = N'Parameters';

SELECT CONCAT('ADMIN|', t.Id, '|', u.Id)
FROM dbo.AbpTenants t JOIN dbo.AbpUsers u ON u.TenantId = t.Id
WHERE t.TenancyName = N'Default' AND u.UserName = N'admin'
  AND t.IsActive = 1 AND u.IsActive = 1 AND t.IsDeleted = 0 AND u.IsDeleted = 0;

SELECT CONCAT('ROW|', Id, '|', TenantId, '|', UserId, '|', ServiceName, '|', MethodName, '|',
              DATALENGTH(Parameters), '|', Parameters)
FROM dbo.AbpAuditLogs WHERE CHARINDEX(N'$(Marker)', Parameters) > 0 ORDER BY Id;

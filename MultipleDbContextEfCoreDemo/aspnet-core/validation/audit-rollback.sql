SET NOCOUNT ON;
SELECT CONCAT('DATABASE|', DB_NAME());
SELECT CONCAT('ADMIN|', t.Id, '|', u.Id)
FROM dbo.AbpTenants t JOIN dbo.AbpUsers u ON u.TenantId = t.Id
WHERE t.TenancyName = N'Default' AND u.UserName = N'admin'
  AND t.IsActive = 1 AND u.IsActive = 1 AND t.IsDeleted = 0 AND u.IsDeleted = 0;
SELECT CONCAT('PERSON|', Id, '|', Name)
FROM dbo.Persons WHERE CHARINDEX(N'$(Marker)', Name) > 0 ORDER BY Id;
SELECT CONCAT('AUDIT|', Id, '|', TenantId, '|', UserId, '|', ServiceName, '|', MethodName, '|',
              Parameters, '|', COALESCE(ExceptionMessage, N'<NULL>'), '|',
              COALESCE(REPLACE(LEFT(Exception, CHARINDEX(CHAR(10), Exception + CHAR(10)) - 1), CHAR(13), N''), N'<NULL>'))
FROM dbo.AbpAuditLogs WHERE CHARINDEX(N'$(Marker)', Parameters) > 0 ORDER BY Id;

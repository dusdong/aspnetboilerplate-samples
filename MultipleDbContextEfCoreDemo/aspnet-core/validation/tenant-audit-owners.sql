SELECT CONCAT('OWNER|', t.TenancyName, '|', t.Id, '|', u.Id)
FROM dbo.AbpTenants t JOIN dbo.AbpUsers u ON u.TenantId = t.Id
WHERE u.UserName = N'admin' AND NULLIF(t.ConnectionString, N'') IS NULL
  AND t.IsActive = 1 AND u.IsActive = 1 AND t.IsDeleted = 0 AND u.IsDeleted = 0
ORDER BY t.Id;

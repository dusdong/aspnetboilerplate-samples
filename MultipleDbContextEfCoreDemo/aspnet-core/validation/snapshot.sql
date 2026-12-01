SET NOCOUNT ON;
SELECT CONCAT('SERVER|', CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(30)), '|', CAST(SERVERPROPERTY('Edition') AS nvarchar(120)));
SELECT CONCAT('DATABASE|', DB_NAME());
SELECT CONCAT('TABLE_COUNT|', COUNT(*)) FROM sys.tables WHERE is_ms_shipped = 0;
SELECT CONCAT('TABLE|', SCHEMA_NAME(schema_id), '.', name) FROM sys.tables WHERE is_ms_shipped = 0 ORDER BY SCHEMA_NAME(schema_id), name;
IF OBJECT_ID(N'dbo.__EFMigrationsHistory', N'U') IS NOT NULL
    SELECT CONCAT('MIGRATION|', MigrationId, '|', ProductVersion) FROM dbo.__EFMigrationsHistory ORDER BY MigrationId;

IF OBJECT_ID(N'dbo.AbpTenants', N'U') IS NOT NULL
    SELECT CONCAT('TENANT|', Id, '|', TenancyName, '|', Name, '|', EditionId, '|', IsActive, '|', IsDeleted, '|', CASE WHEN NULLIF(ConnectionString, N'') IS NULL THEN 'shared' ELSE 'dedicated' END) FROM dbo.AbpTenants ORDER BY Id;
IF OBJECT_ID(N'dbo.AbpEditions', N'U') IS NOT NULL
    SELECT CONCAT('EDITION|', Id, '|', Name, '|', DisplayName) FROM dbo.AbpEditions ORDER BY Id;
IF OBJECT_ID(N'dbo.AbpUsers', N'U') IS NOT NULL
    SELECT CONCAT('USER|', Id, '|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', UserName, '|', IsActive, '|', IsDeleted) FROM dbo.AbpUsers ORDER BY Id;
IF OBJECT_ID(N'dbo.AbpRoles', N'U') IS NOT NULL
    SELECT CONCAT('ROLE|', Id, '|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', Name, '|', IsDefault, '|', IsStatic, '|', IsDeleted) FROM dbo.AbpRoles ORDER BY Id;
IF OBJECT_ID(N'dbo.AbpUserRoles', N'U') IS NOT NULL
    SELECT CONCAT('USER_ROLE|', m.Id, '|', ISNULL(CONVERT(nvarchar(20), m.TenantId), 'HOST'), '|', m.UserId, '|', u.UserName, '|', m.RoleId, '|', r.Name)
    FROM dbo.AbpUserRoles m INNER JOIN dbo.AbpUsers u ON m.UserId = u.Id INNER JOIN dbo.AbpRoles r ON m.RoleId = r.Id ORDER BY m.Id;
IF OBJECT_ID(N'dbo.AbpPermissions', N'U') IS NOT NULL
BEGIN
    SELECT CONCAT('PERMISSION_COUNT|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', COUNT(*))
    FROM dbo.AbpPermissions GROUP BY TenantId ORDER BY TenantId;

    SELECT CONCAT('PERMISSION|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', Discriminator,
                  '|', ISNULL(CONVERT(nvarchar(20), RoleId), 'NONE'), '|', ISNULL(CONVERT(nvarchar(20), UserId), 'NONE'),
                  '|', Name, '|', IsGranted, '|', Id)
    FROM dbo.AbpPermissions ORDER BY TenantId, Name, Discriminator, Id;
END;
IF OBJECT_ID(N'dbo.AbpLanguages', N'U') IS NOT NULL
    SELECT CONCAT('LANGUAGE|', Id, '|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', Name) FROM dbo.AbpLanguages ORDER BY Id;
IF OBJECT_ID(N'dbo.AbpSettings', N'U') IS NOT NULL
    SELECT CONCAT('SETTING_KEY|', Id, '|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', Name) FROM dbo.AbpSettings ORDER BY Id;
IF OBJECT_ID(N'dbo.AbpFeatures', N'U') IS NOT NULL
    SELECT CONCAT('FEATURE_KEY|', Id, '|', ISNULL(CONVERT(nvarchar(20), TenantId), 'HOST'), '|', Name) FROM dbo.AbpFeatures ORDER BY Id;

BEGIN TRY
    EXEC(N'SELECT CONCAT(''PERSONS_COUNT|'', COUNT(*)) FROM dbo.Persons;
           SELECT CONCAT(''PERSON|'', Id, ''|'', Name) FROM dbo.Persons ORDER BY Id;');
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 208 THROW;
    SELECT CONCAT('PERSONS_ABSENT|', ERROR_NUMBER(), '|', ERROR_MESSAGE());
END CATCH;
BEGIN TRY
    EXEC(N'SELECT CONCAT(''COURSES_COUNT|'', COUNT(*)) FROM dbo.Courses;
           SELECT CONCAT(''COURSE|'', Id, ''|'', Name) FROM dbo.Courses ORDER BY Id;');
END TRY
BEGIN CATCH
    IF ERROR_NUMBER() <> 208 THROW;
    SELECT CONCAT('COURSES_ABSENT|', ERROR_NUMBER(), '|', ERROR_MESSAGE());
END CATCH;

# Samples 本地清单

`samples_validation` 与各样例目录并列。两个维护入口共用这里的包核验、构建与资源管理逻辑，产品工程无需导入这些脚本。维护批各入口在 `validators.json` 记录本目录的 Python 文件摘要。双库的旧批和公开模式在 `candidate-files` 保留用到的共用包核验源码。

JSON 中路径用绝对路径。清单应在运行前独立核对并冻结，调用时用另存的摘要。禁止用当前运行输出重签输入。

- `mode` 固定为 `local-servicing`，`samplesCommit` 为 `servicing.BASE`。未提交的覆盖层单独登记。新的 Samples 提交需先审查基线与拓扑。
- `allowlist` 和 `allowlistSha256` 指向白名单及其摘要。白名单包含 `commit` 与 `files`，以源码相对路径映射到 `before`、`after` 两个 SHA-256，新文件的前值为 null。相邻 `overlay/` 按同路径存放替换内容。
- `frozen` 和 `frozenSha256` 指向框架冻结清单及其摘要。核对其 `source.commit`、`version` 和 `mapping.sha256` 后，分别填入 `frameworkCommit`、`version`、`mappingSha256`。框架全量 11 件和两件独立复用各自校验，复用登记只列 Du 内部依赖，完整选中组与还原图另行核对。
- `mirror` 指向第三方离线平铺包目录。框架包与复用包使用不同本地源并按精确 ID 映射。SimpleTaskSystem 的旧对照另需 `signedManifest` 和 `signedCache`，分别为旧公开签后清单和按小写包名、版本分层的只读包目录。
- `roles` 固定为 `{role: topology(role) for role in ENTRIES}` 对应的 JSON 对象，覆盖两款样例的四个入口。`pins[role][project]` 在覆盖层应用后登记工程文件的 `before` 和 `after` SHA-256，计算时保留字节和换行，仅改该角色的 Du 精确版本，SimpleTaskSystem Host 额外附加 BCL 下限。每次导出重新验算。

`export.json` 区分原始 Git blob、未提交覆盖层和本地角色替换。预验既不生成提交，也不替代公开包和历史批的独立验收。

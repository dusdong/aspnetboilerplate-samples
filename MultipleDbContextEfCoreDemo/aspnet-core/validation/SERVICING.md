# 双库维护批预验

在本目录使用已批准的本地清单和独立提供的 SHA-256。运行前准备已缓存的固定镜像、.NET SDK 10.0.404、10.0.16 共享框架及私有输出、用户、临时文件和 NuGet 目录。预验不下载镜像或还原包。

```sh
python3 -B verify-r5.py --output "$PRIVATE_OUTPUT" --mode db05 \
  --servicing "$LOCAL_INPUT" --servicing-sha256 "$APPROVED_SHA256"
python3 -B -m unittest discover -v -p 'test*.py'
```

`--servicing` 和现有的 `--batch`、`--manifest` 互斥，只能运行 db05。角色和审计仍走原公开入口。两个入口分别从固定 Git 对象导出，覆盖层只应用清单内本样例 aspnet-core 路径。迁移器和 Probe 各有独立的还原缓存和发布目录，按项目核对条件引用、包源、包内边、运行图和程序集。SQL 快照须显示两个库的业务表分别归属正确，提交的唯一标记能独立重读，异常回滚的标记不落库，迁移重跑前后快照相同。结果见 `assertions.json`、`*-loaded-reconciliation.json`、`exits.tsv` 及 `outcome.txt`。现场文件及 SQL 证据只留私有目录。

验证器依赖同仓 [samples_validation](../../../samples_validation/README.md)，请保留其与样例目录的相对位置。旧批使用对应历史提交的原验证器。

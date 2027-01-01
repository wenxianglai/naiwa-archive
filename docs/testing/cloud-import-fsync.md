# 导入时最后一档缩略图写入失败后的重试

在项目根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。临时目录所在的文件系统需支持硬链接。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_import_fsync.py
# 在安装 PostgreSQL 服务端工具的 POSIX 环境中再执行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_import_fsync.py
```

数据库开关只对单条命令生效。测试复用[批次测试的隔离环境](cloud-batch-overlap.md)，用临时源库、目标库和合成 PNG 生成 ZIP。PostgreSQL 模式在禁用 TCP 的独立实例中核对私有 Unix socket、数据目录、角色和库名。平台或工具不满足要求时，请查看 pytest 的跳过原因。

1. 在目标库预先放入另一张图片。导入时按文件身份匹配新图的 640 像素缩略图，在原图和 320 像素缩略图写入后，仅让该文件的 `fsync` 抛出 `ENOSPC`。测试不会实际填满磁盘。
2. 比较失败前后的业务表、媒体字节和修改时间，确认没有新增待审图、完成报告或批次凭据。进度日志只应包含该图的 `applying` 记录。
3. 在同一目标中重新预览并确认原 ZIP。新增一张上架图和一张待审图，核验两项均通过。再次执行时两项均跳过，媒体、业务数据和首次成功批次的核验结果保持不变。

此场景只模拟提交前一次同步失败。清理文件时再次出错、进程终止和断电持久性均超出本用例范围。PostgreSQL 序列可能因回滚产生空号，断言使用重试报告中的实际目标 ID。

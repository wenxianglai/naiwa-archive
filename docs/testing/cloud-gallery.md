# 合成图库测试

从项目根目录打开 VS Code Terminal，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。以下命令使用 Bash，每次只对指定测试设置数据库开关。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_gallery.py
```

在装有 PostgreSQL 服务端工具的 POSIX 开发环境，可再运行下面的一组命令。无需提供数据库地址或密码。

```bash
# 仍在 backend/ 下
pg_config --bindir
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_gallery.py
```

本文件的 PostgreSQL 用例通过 `local_postgres` 启动临时实例，禁用 TCP，并核对私有 Unix socket 和数据目录。校验结束后立即释放启动连接池。每次构建由 `tests.stores.store` 使用独立连接创建单独的 schema。仅运行 SQLite 或缺少服务端工具时，pytest 会标出跳过的 PostgreSQL 用例。

临时实例启动前和每次构建图库前，fixture 都会在测试进程中清除继承的 `PG*` 设置，并把 `PGPASSFILE` 指向测试目录。这能避免终端中指定的备库、客户端编码或认证要求影响测试。pytest 在用例结束后还原环境。请勿将 `NAIWA_TEST_POSTGRES` 全局导出，仓库其他测试可能会使用已配置的数据库。

## 在新用例里使用

仅在需要的测试模块中从 `tests.cloud_support.gallery` 导入三个 fixture。这样 pytest 收集用例时不会读取项目的 `.env` 或加载本地搜索模型。`project` 为 `local_postgres` 提供空目录。退出 `with` 时关闭 Session、释放数据库并删除临时图库，测试结束后停止并移除临时实例。

```python
from sqlalchemy.orm import Session

from app.schemas.archive import SearchQuery
from app.services.archive import Archive
from tests.cloud_support.gallery import gallery as gallery, local_postgres as local_postgres, project as project


def test_visible_count(gallery):
    with gallery(seed=17, size=6, mode="metadata") as (root, engine), Session(engine) as db:
        page = Archive(db, root, None).search(SearchQuery.model_validate({}))
        assert page.total == 4
```

- `seed` 使用整数，`size` 为 1 到 24 的整数，默认 6。相同参数固定业务字段、时间和点赞关系。默认六张中有四张可见、一张待审、一张下架，另有同名用户、顺序不同的标签、无所属合集的图片和一个空合集。账号只用于关系测试。
- `metadata` 是默认模式，文件大小和摘要均为查询占位值，媒体目录为空。
- 读取文件、校验摘要或测试重复入库时用 `mode="media"`。样本通过 `ingest` 写入临时目录，从 PNG 开始与 JPEG 交替，每张都有 320 像素缩略图。重复测试可将原图再次传给 `ingest`。

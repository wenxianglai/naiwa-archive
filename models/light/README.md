# 奶蛙轻量审核模型

推理代码和权重来自 [naiwa-yolo-model](https://github.com/JunWeiLi233/naiwa-yolo-model)，沿用 [MIT 许可](LICENSE)。这里仅保留角色识别、水印检测和高清预览用到的 CPU 推理代码。

角色检测器使用变装样本复训后的分类参数。版本由检测权重的 SHA-256 二进制摘要和原样配置文件拼接后求 SHA-256 得到。当前版本为 `light-900d018c10a06ae109ebee8052ab85f8656876ab550e605aeda229fc15248269`。更新权重时要同时核对配置、推理代码和集成测试。

从项目根目录安装独立推理环境。

```sh
uv venv --python 3.12 models/light/.venv
uv pip install --python models/light/.venv -r models/light/requirements.txt
```

重启管理端后自动扫描待审图片。角色建议只影响审核次序，水印检测与修复预览可选。管理员可直接通过原图。配置和操作见[管理端说明](../../docs/ADMIN.md#light)。

从 `backend/` 运行真实权重测试。测试使用临时图库。

```sh
uv run --python 3.11 --with-requirements requirements-dev.txt python -m pytest -q tests/test_light_models.py
```

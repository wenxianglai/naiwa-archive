import pytest


@pytest.fixture(autouse=True)
def isolate_light_models(monkeypatch):
    """避免开发机的轻量模型配置改变其他测试的审核和搜索模式。"""
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", "")

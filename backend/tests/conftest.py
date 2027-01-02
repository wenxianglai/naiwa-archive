"""常规测试与开发机上的模型安装隔离。轻量集成测试自行指定模型。"""
import pytest


@pytest.fixture(autouse=True)
def isolated_models(monkeypatch):
    monkeypatch.setenv("NAIWA_LIGHT_MODELS", "")
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", "")


@pytest.fixture(autouse=True)
def isolated_redis(monkeypatch):
    monkeypatch.setenv("NAIWA_REDIS_URL", "")

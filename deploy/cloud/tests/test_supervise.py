import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest


DEPLOYMENT_METADATA = {
    "NAIWA_CHECKS_ENV": "staging",
    "RAILWAY_GIT_COMMIT_SHA": "a" * 40,
    "NAIWA_DEPLOYED_AT": "2026-12-30T12:00:00Z",
    "NAIWA_MODEL_OPERATOR_EMAIL": "runner@example.org",
    "NAIWA_MODEL_WORKER_KEY": "b" * 64,
}


@pytest.mark.parametrize(
    "metadata", [{}, {"NAIWA_CHECKS_ENV": "staging"}, DEPLOYMENT_METADATA], ids=["unset", "staging", "all"]
)
def test_supervisor_passes_deployment_metadata_only_to_portal(tmp_path, monkeypatch, metadata):
    settings = dict.fromkeys(
        (
            "PATH", "HOME", "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE", "OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS", "NAIWA_PRODUCTION", "NAIWA_DB_HOST", "NAIWA_DB_PORT",
            "NAIWA_DB_SSLMODE", "NAIWA_DB_SSLROOTCERT", "NAIWA_DB_NAME", "DB_REF",
            "NAIWA_ADMIN_PASSWORD", "NAIWA_PUBLISHER_PASSWORD", "NAIWA_BACKUP_PASSWORD",
            "R2_ACCOUNT_ID", "R2_BUCKET", "R2_SECRET_ACCESS_KEY", "R2_ACCESS_KEY_ID",
            "NAIWA_ACCESS_TEAM", "NAIWA_ACCESS_AUD", "NAIWA_ACCESS_EMAIL", "TUNNEL_TOKEN",
            "RESTIC_PASSWORD", "AVATAR_BACKUP_KEY", "AVATAR_API_SERVICE", "UNRELATED_SECRET",
        ),
        "test",
    )
    settings.update(metadata, NAIWA_STORAGE=str(tmp_path))
    source = Path(__file__).resolve().parents[1] / "admin" / "supervise.py"
    spec = spec_from_file_location("supervise_under_test", source)
    supervise = module_from_spec(spec)
    subprocess = SimpleNamespace(
        run=Mock(),
        Popen=Mock(side_effect=lambda *_args, **_kwargs: Mock(poll=Mock(return_value=None))),
    )

    with patch.dict(os.environ, settings, clear=True):
        spec.loader.exec_module(supervise)
        monkeypatch.setattr(supervise, "subprocess", subprocess)
        monkeypatch.setattr(supervise, "status", lambda port, _: 403 if port == 18766 else 200)
        clock = SimpleNamespace(time=lambda: 1, sleep=Mock(side_effect=SystemExit(0)))
        monkeypatch.setattr(supervise, "time", clock)
        with pytest.raises(SystemExit):
            supervise.main()

    children = {
        args[2] if args[1] == "-m" else args[0]: kwargs["env"]
        for (args,), kwargs in subprocess.Popen.call_args_list
    }
    children["bootstrap"] = subprocess.run.call_args.kwargs["env"]
    assert children.keys() == {"uvicorn", "cloudflared", "scripts.publish_r2", "cloud_backup", "bootstrap"}
    for name, env in children.items():
        expected = metadata if name == "uvicorn" else {}
        assert {key: env[key] for key in DEPLOYMENT_METADATA if key in env} == expected
        assert "UNRELATED_SECRET" not in env
    assert {"TUNNEL_TOKEN", "R2_SECRET_ACCESS_KEY", "RESTIC_PASSWORD"}.isdisjoint(children["uvicorn"])

from datetime import datetime
from pathlib import Path

import pytest

from habitus.config import Config
from habitus.db import migrate


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setattr(
        Config, "now", lambda self: datetime.fromisoformat("2026-01-14T10:11:12+00:00")
    )
    config = Config(data=tmp_path / "data", weather_enabled=False)
    migrate(config)
    return config


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"

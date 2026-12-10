import sys

import pytest

from scripts.embed_movies import main


def test_rejects_zero_batch_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--batch-size", "0"])

    with pytest.raises(SystemExit, match="--batch-size must be positive"):
        main()


def test_rejects_wrong_dimensions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--dimensions", "2048"])

    with pytest.raises(SystemExit, match="--dimensions"):
        main()


def test_rejects_non_positive_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--ollama-timeout", "0"])

    with pytest.raises(SystemExit, match="--ollama-timeout must be positive"):
        main()

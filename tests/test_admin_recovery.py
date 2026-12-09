from __future__ import annotations

from pathlib import Path

import pytest

from news_bulletin_playlist import cli
from news_bulletin_playlist.admin_credential import (
    RECOVERY_CONFIRMATION,
    AdminCredential,
    AdminCredentialStore,
)

_PASSWORD = "new-password-long-enough"


def _args(root: Path, confirm: str = RECOVERY_CONFIRMATION) -> list[str]:
    return [
        "admin-recover",
        "--data-dir",
        str(root),
        "--username",
        "operator",
        "--confirm",
        confirm,
    ]


def test_recovery_cli_requires_confirmation_before_prompting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_prompt(prompt: str) -> str:
        pytest.fail("Must not prompt without explicit confirmation")

    monkeypatch.setattr(cli, "getpass", unexpected_prompt)
    with pytest.raises(SystemExit) as exc:
        cli.main(_args(tmp_path, "no"))
    assert exc.value.code == 2


def test_recovery_cli_checks_confirmation_and_does_not_print_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = AdminCredentialStore(tmp_path)
    original = AdminCredential.create("admin", "old-password-long-enough")
    store.initialize(original)
    answers = iter([_PASSWORD, "mismatch"])
    monkeypatch.setattr(cli, "getpass", lambda prompt: next(answers))
    with pytest.raises(SystemExit) as exc:
        cli.main(_args(tmp_path))
    assert exc.value.code == 2
    assert store.load() == original
    answers = iter([_PASSWORD, _PASSWORD])
    assert cli.main(_args(tmp_path)) == 0
    recovered = store.load()
    assert recovered is not None
    assert recovered.matches("operator", _PASSWORD)
    assert not recovered.matches("admin", "old-password-long-enough")
    captured = capsys.readouterr()
    assert _PASSWORD not in captured.out
    assert _PASSWORD not in captured.err

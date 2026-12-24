from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CI_PATH = ROOT / ".github/workflows/ci.yml"
CONCURRENCY_GROUP = (
    "${{ github.workflow }}-${{ github.event_name == 'pull_request' "
    "&& format('pr-{0}', github.event.pull_request.number) "
    "|| format('run-{0}-{1}', github.run_id, github.run_attempt) }}"
)
CONCURRENCY_CANCEL = "${{ github.event_name == 'pull_request' }}"


def _workflow() -> dict[object, object]:
    payload = yaml.load(CI_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(payload, dict), "CI workflow must parse to a mapping"
    return payload


def _assert_concurrency(payload: object) -> None:
    assert isinstance(payload, dict)
    assert payload.get("concurrency") == {
        "group": CONCURRENCY_GROUP,
        "cancel-in-progress": CONCURRENCY_CANCEL,
    }


def test_ci_concurrency_is_scoped_to_pr_or_run_attempt() -> None:
    _assert_concurrency(_workflow())


@pytest.mark.parametrize("setting", ["group", "cancel-in-progress"])
@pytest.mark.parametrize("decoy", ["comment", "other-key"])
def test_inactive_concurrency_values_do_not_satisfy_contract(setting: str, decoy: str) -> None:
    content = CI_PATH.read_text(encoding="utf-8")
    expected = CONCURRENCY_GROUP if setting == "group" else CONCURRENCY_CANCEL
    original = f"  {setting}: {expected}"
    assert original in content
    content = content.replace(original, f"  {setting}: incorrect", 1)
    if decoy == "comment":
        content += f"\n# {original}\n"
    else:
        content += f'\nother-key: "{expected}"\n'
    with pytest.raises(AssertionError):
        _assert_concurrency(yaml.load(content, Loader=yaml.BaseLoader))


def test_required_ci_check_runs_for_every_pull_request() -> None:
    workflow = _workflow()
    trigger = workflow.get("on")
    assert isinstance(trigger, dict), "workflow on trigger must be a mapping"
    assert trigger.get("push") == {"branches": ["main"]}
    # Required checks must not be skipped for docs-only or admin-only PRs.
    assert trigger.get("pull_request") == {}


def test_untrusted_pr_ci_never_persists_checkout_credentials() -> None:
    workflow = _workflow()
    assert workflow.get("permissions") == {"contents": "read"}

    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict)
    test_job = jobs.get("test")
    assert isinstance(test_job, dict)
    steps = test_job.get("steps")
    assert isinstance(steps, list)

    checkouts = [
        step
        for step in steps
        if isinstance(step, dict)
        and isinstance(step.get("uses"), str)
        and str(step["uses"]).startswith("actions/checkout@")
    ]
    assert len(checkouts) == 1
    checkout_config = checkouts[0].get("with")
    assert isinstance(checkout_config, dict)
    assert checkout_config.get("persist-credentials") == "false"


def test_ci_uses_only_python_315_without_a_matrix() -> None:
    workflow = _workflow()
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict)
    job = jobs.get("test")
    assert isinstance(job, dict)
    assert "strategy" not in job, "single-interpreter CI must not create a matrix"
    steps = job.get("steps")
    assert isinstance(steps, list)
    setup_steps = [
        step
        for step in steps
        if isinstance(step, dict)
        and isinstance(step.get("uses"), str)
        and str(step["uses"]).startswith("actions/setup-python@")
    ]
    assert len(setup_steps) == 1
    config = setup_steps[0].get("with")
    assert isinstance(config, dict)
    assert config.get("python-version") == "3.15"


def test_ci_verifies_pinned_uv_and_uses_one_explicit_environment() -> None:
    workflow = _workflow()
    job = workflow["jobs"]["test"]
    steps = job["steps"]
    uv_setup = [step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert len(uv_setup) == 1
    assert uv_setup[0]["uses"] == "astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951"
    assert uv_setup[0]["with"] == {
        "version-file": "pyproject.toml",
        "checksum": "${{ steps.uv-pin.outputs.sha256 }}",
        "require-checksums": "true",
        "download-from-astral-mirror": "false",
        "enable-cache": "false",
    }
    commands = [str(step.get("run", "")) for step in steps]
    assert any("read_uv_pin.py github-output" in command for command in commands)
    assert any("uv venv --python" in command for command in commands)
    assert any(
        "uv pip install --python .venv/bin/python -e '.[dev]'" in command for command in commands
    )
    assert ".venv/bin/ruff check ." in commands
    assert ".venv/bin/ruff format --check ." in commands
    assert ".venv/bin/python -m mypy src" in commands
    assert ".venv/bin/python -m pytest" in commands
    assert (
        ".venv/bin/python -I scripts/check_python_dependency_audit.py snapshot-installed"
        in "\n".join(commands)
    )
    assert all("python -m pip" not in command for command in commands)
    assert all(not command.lstrip().startswith("pip install") for command in commands)


def test_uv_pin_reader_fails_closed_for_missing_or_ambiguous_pin(tmp_path: Path) -> None:
    from scripts.read_uv_pin import read_pin

    valid = (
        "# renovate: datasource=github-release-attachments depName=astral-sh/uv\n"
        '[tool.uv]\nrequired-version = "==0.14.0" # uv-sha256: ' + "a" * 64 + "\n"
    )
    path = tmp_path / "pyproject.toml"
    path.write_text(valid, encoding="utf-8")
    assert read_pin(path) == ("0.14.0", "a" * 64)
    for invalid in (
        '[tool.uv]\nrequired-version = "==0.14.0"\n',
        valid + valid,
        valid.replace("a" * 64, "A" * 64),
        valid.replace("==0.14.0", "==0.14.0rc1"),
        valid.replace("a" * 64, "a" * 63),
        valid.replace("# uv-sha256: ", "# uv-sha256: " + "b" * 64 + "\n# uv-sha256: "),
    ):
        path.write_text(invalid, encoding="utf-8")
        with pytest.raises(ValueError):
            read_pin(path)


def test_uv_policy_and_optional_dependency_groups_are_centralized() -> None:
    from scripts.read_uv_pin import read_pin

    path = ROOT / "pyproject.toml"
    project = tomllib.loads(path.read_text(encoding="utf-8"))
    uv = project["tool"]["uv"]
    version, _ = read_pin(path)
    assert uv["required-version"] == f"=={version}"
    assert uv["exclude-newer"] == "P3D"
    assert uv["python-downloads"] == "never"
    groups = project["dependency-groups"]
    assert groups["coverage"] == ["pytest-cov>=6,<8"]
    assert groups["cover-renderer"] == ["CairoSVG>=2.9.1,<3", "Pillow>=13,<14"]
    assert "dev" in project["project"]["optional-dependencies"]
    assert "CairoSVG" not in str(project["project"]["dependencies"])

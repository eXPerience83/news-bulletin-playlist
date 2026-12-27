"""Pull requests remain build-only; release workflows are owner-dispatched."""

from pathlib import Path

import pytest
import yaml


def _check_workflows(workflows: Path) -> None:
    for path in workflows.glob("*.y*ml"):
        source = path.read_text(encoding="utf-8")
        workflow = yaml.load(source, Loader=yaml.BaseLoader)
        assert not path.name.startswith("publish-pr-candidate")
        events = workflow["on"]
        assert "issue_comment" not in events
        assert "/publish-candidate" not in source
        assert "candidate-images-run-" not in source
        assert ":dev-amd64" not in source
        if path.name != "container.yml":
            continue
        assert "pull_request" in events
        for scope in (workflow, *workflow["jobs"].values()):
            permissions = scope.get("permissions", {})
            assert permissions in ("read-all", {}) or (
                isinstance(permissions, dict) and permissions.get("packages") != "write"
            )


def test_pr_comments_cannot_publish_images() -> None:
    workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
    assert (workflows / "container.yml").is_file()
    _check_workflows(workflows)


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("publisher.yaml", "on: issue_comment"),
        ("container.yml", "on: push\n# pull_request:"),
        ("container.yml", "on: pull_request\npermissions: write-all\njobs: {}"),
        ("container.yml", 'on: pull_request\npermissions: {packages: "write"}\njobs: {}'),
        ("container.yml", "on: pull_request\njobs: {build: {permissions: {packages:  write}}}"),
    ],
)
def test_candidate_contract_rejects_regressions(tmp_path: Path, name: str, source: str) -> None:
    (tmp_path / name).write_text(source, encoding="utf-8")
    with pytest.raises(AssertionError):
        _check_workflows(tmp_path)

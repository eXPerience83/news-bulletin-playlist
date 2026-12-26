"""Pull requests remain build-only; release workflows are owner-dispatched."""

from pathlib import Path

import yaml


def test_pr_comments_cannot_publish_images() -> None:
    workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
    for path in workflows.glob("*.yml"):
        source = path.read_text(encoding="utf-8")
        workflow = yaml.load(source, Loader=yaml.BaseLoader)
        assert not path.name.startswith("publish-pr-candidate")
        assert "issue_comment" not in workflow["on"]
        assert "/publish-candidate" not in source
        assert "candidate-images-run-" not in source
        assert ":dev-amd64" not in source
    container = (workflows / "container.yml").read_text(encoding="utf-8")
    assert "pull_request:" in container
    assert "packages: write" not in container

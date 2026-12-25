"""Workflow contract for the playlist cover renderer."""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github/workflows/render-playlist-covers.yml"


def test_cover_render_uses_immutable_actions() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in workflow
    assert "uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in workflow
    assert "uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951" in workflow

    references = [
        line.split("uses: ", 1)[1].split()[0]
        for line in workflow.splitlines()
        if line.lstrip().startswith(("uses: ", "- uses: "))
    ]
    assert references
    for reference in references:
        _, separator, sha = reference.rpartition("@")
        assert separator and len(sha) == 40 and all(c in "0123456789abcdef" for c in sha)


def test_cover_render_is_read_only_and_uploads_review_artifact() -> None:
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert workflow["on"] == {
        "pull_request": {
            "branches": ["main"],
            "paths": [
                "assets/covers/master/**",
                ".github/workflows/render-playlist-covers.yml",
                "scripts/read_uv_pin.py",
            ],
        },
        "workflow_dispatch": "",
    }
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["render"]
    assert "permissions" not in job
    steps = job["steps"]
    checkout = steps[0]
    assert checkout["with"]["persist-credentials"] == "false"
    commands = "\n".join(step.get("run", "") for step in steps)
    for command in ("git add", "git commit", "git push", "gh pr"):
        assert command not in commands
    assert 'output_dir = Path(os.environ["RUNNER_TEMP"]) / "rendered-covers"' in commands
    assert "output_dir.mkdir()" in commands
    assert 'git rev-parse HEAD > "$RUNNER_TEMP/rendered-covers/REVISION"' in commands
    assert 'cd "$RUNNER_TEMP/rendered-covers"' in commands
    assert "sha256sum -- *.jpg > SHA256SUMS" in commands

    upload = steps[-1]
    assert upload["uses"] == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert upload["with"] == {
        "name": "playlist-covers-${{ github.sha }}",
        "path": "${{ runner.temp }}/rendered-covers/",
        "if-no-files-found": "error",
        "retention-days": "7",
        "compression-level": "0",
    }

"""Language is a manual choice, never a delivery toggle or a shared override."""
from pathlib import Path

import pytest
import yaml


@pytest.mark.parametrize("name,key", [
    ("daily_brief", "US_BRIEF_LANGUAGE"), ("daily_brief_cn", "CN_BRIEF_LANGUAGE"),
    ("weekly_digest", "WEEKLY_DIGEST_LANGUAGE"),
])
def test_language_choice_is_local_to_dispatch(name, key):
    flow = yaml.load((Path(".github/workflows") / f"{name}.yml").read_text("utf8"), Loader=yaml.BaseLoader)
    inputs = flow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] == "true"
    choice = inputs["language"]
    assert choice["type"] == "choice" and choice["required"] == "false"
    assert choice["default"] == " " and choice["options"] == [" ", "Mandarin", "English"]
    assert "language" not in flow["concurrency"]["group"] and "language" not in flow["run-name"]
    variables = {"US_BRIEF_LANGUAGE", "CN_BRIEF_LANGUAGE", "WEEKLY_DIGEST_LANGUAGE"}
    for step in flow["jobs"]["brief"]["steps"]:
        env = step.get("env", {})
        assert "language" not in step.get("if", "")
        if step.get("id") in ("generate", "preview") or step.get("uses") == "./.github/actions/late-notice":
            assert env.keys() & variables == {key}
            assert env[key] == "${{ github.event_name == 'workflow_dispatch' && inputs.language != ' ' && inputs.language || vars." + key + " || '' }}"
        else:
            assert not env.keys() & variables

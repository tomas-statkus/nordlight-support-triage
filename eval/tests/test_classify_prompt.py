import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_eval  # noqa: E402

EXPECTED_PROMPT_ID = "98522427"  # v3, see CLAUDE.md and README "Prompt versions"
TRIAGE_WORKFLOW = Path(__file__).resolve().parents[2] / "workflows" / "support-triage.json"
# The node's body is an n8n expression (starts with "=", contains {{ }}), not plain JSON,
# so pull out the system message's JSON string literal and decode that.
SYSTEM_CONTENT = re.compile(r'"role":\s*"system",\s*"content":\s*("(?:[^"\\]|\\.)*")')

CHANGED = (
    "A new prompt needs a new evaluation run: run `python3 eval/run_eval.py`, "
    "save eval/results/latest.* as results_vN.*, then update EXPECTED_PROMPT_ID."
)


def workflow_prompt():
    workflow = json.loads(TRIAGE_WORKFLOW.read_text(encoding="utf-8"))
    node = next(n for n in workflow["nodes"] if n["name"] == "Classify (Ollama)")
    matches = SYSTEM_CONTENT.findall(node["parameters"]["jsonBody"])
    if len(matches) != 1:
        raise AssertionError(f"Expected one system message in the Classify node, found {len(matches)}")
    return json.loads(matches[0]).strip()


class ClassifyPromptTests(unittest.TestCase):
    def test_classify_prompt_file_is_still_v3(self):
        self.assertEqual(
            run_eval.prompt_id(run_eval.load_prompt()),
            EXPECTED_PROMPT_ID,
            f"eval/data/classify_prompt.txt changed. {CHANGED}",
        )

    def test_workflow_sends_the_v3_prompt(self):
        self.assertEqual(
            run_eval.prompt_id(workflow_prompt()),
            EXPECTED_PROMPT_ID,
            "The Classify (Ollama) prompt in workflows/support-triage.json no longer matches v3. "
            f"{CHANGED}",
        )


if __name__ == "__main__":
    unittest.main()

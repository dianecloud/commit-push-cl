"""Offline checks for stale.yml (requires PyYAML).

Run with python -m unittest discover -s tests -p test_stale_workflow.py.
"""

import unittest
from pathlib import Path

import yaml


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/stale.yml"
STALE_WINDOWS = (("issue", "60", "5"), ("pr", "30", "10"))


class StaleWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Keep GitHub Actions keys such as "on" and action inputs as strings.
        with WORKFLOW.open(encoding="utf-8") as source:
            cls.workflow = yaml.load(source, Loader=yaml.BaseLoader)

    def action_step(self, action, jobs):
        steps = [
            step
            for job in jobs
            for step in job.get("steps", [])
            if step.get("uses", "").partition("@")[0] == action
        ]
        self.assertEqual(len(steps), 1, f"Expected one {action} step under jobs.*.steps")
        return steps[0]

    def stale_inputs(self):
        return self.action_step("actions/stale", [self.workflow["jobs"]["stale"]])["with"]

    def artifact_inputs(self):
        return self.action_step(
            "actions/upload-artifact", self.workflow["jobs"].values()
        )["with"]

    def test_stale_job_runs_daily_with_permission_to_close_items(self):
        schedule = self.workflow["on"]["schedule"]
        self.assertIn("30 1 * * *", [trigger["cron"] for trigger in schedule])
        permissions = self.workflow["jobs"]["stale"]["permissions"]
        for scope in ("issues", "pull-requests"):
            with self.subTest(scope=scope):
                self.assertEqual(permissions.get(scope), "write")

    def test_issues_and_prs_use_separate_inactivity_and_close_windows(self):
        inputs = self.stale_inputs()
        for kind, stale_days, close_days in STALE_WINDOWS:
            with self.subTest(kind=kind):
                # Resource-specific values override the shared action inputs.
                self.assertEqual(
                    inputs.get(f"days-before-{kind}-stale", inputs.get("days-before-stale")),
                    stale_days,
                )
                self.assertEqual(
                    inputs.get(f"days-before-{kind}-close", inputs.get("days-before-close")),
                    close_days,
                )

    def test_stale_notices_explain_the_inactivity_and_close_windows(self):
        inputs = self.stale_inputs()
        for kind, stale_days, close_days in STALE_WINDOWS:
            with self.subTest(kind=kind):
                warning = inputs.get(f"stale-{kind}-message", "")
                self.assertRegex(warning, rf"\b{stale_days}\s+days\b")
                self.assertRegex(warning, rf"\bclosed in {close_days}\s+days\b")
                closure = inputs.get(f"close-{kind}-message", "")
                self.assertRegex(closure, rf"\b{close_days}\s+days\b")

    def test_stale_labels_and_exemptions_apply_to_the_right_item_types(self):
        inputs = self.stale_inputs()
        policies = {
            "issue": (
                "no-issue-activity",
                {
                    "bug",
                    "core feature",
                    "enhancement",
                    "good first issue",
                    "help wanted",
                    "needs discussion",
                },
            ),
            "pr": ("no-pr-activity", {"awaiting-approval", "work-in-progress"}),
        }
        for kind, (stale_label, exempt_labels) in policies.items():
            with self.subTest(kind=kind):
                self.assertEqual(inputs.get(f"stale-{kind}-label"), stale_label)
                self.assertEqual(set(inputs[f"exempt-{kind}-labels"].split(",")), exempt_labels)

    def test_artifact_upload_requires_a_nonblank_path(self):
        path = self.artifact_inputs().get("path", "")
        self.assertIsInstance(path, str, "Artifact path must be a YAML scalar")
        self.assertTrue(path.strip(), "Artifact upload requires a file, directory, or glob")

    def test_explicit_artifact_options_use_supported_values(self):
        inputs = self.artifact_inputs()
        allowed = {
            "if-no-files-found": {"warn", "error", "ignore"},
            "compression-level": {str(level) for level in range(10)},
        }
        for key in ("overwrite", "include-hidden-files", "archive"):
            allowed[key] = {"true", "false"}
        for key, values in allowed.items():
            if key in inputs:
                with self.subTest(input=key):
                    self.assertIn(inputs[key], values)
        if "retention-days" in inputs:
            # Zero uses the repository default; the maximum is repository dependent.
            self.assertRegex(inputs["retention-days"], r"\A[0-9]+\Z")

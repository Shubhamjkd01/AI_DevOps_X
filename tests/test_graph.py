"""
Tests for the LangGraph workflow, LangChain Gemma judge, non-Python validation,
orchestrator compatibility, and closed-PR feedback bug fix.
"""
import inspect
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents import judge as judge_module
from agents import orchestrator
from agents import validator as validator_module
from learning import episodic_memory
from learning import grader
from workflow.graph import MAX_ATTEMPTS, workflow_graph


ANALYSIS_JSON = json.dumps(
    {
        "priority": "HIGH",
        "confidence": 0.95,
        "file_path": "main.py",
        "error": "SyntaxError: expected ':'",
        "why": "Missing colon on function definition",
        "failure_category": "SyntaxError",
    }
)

ORIGINAL_CODE = "def greet(name)\n    return f'hi {name}'\n"
VALID_FIX = "def greet(name):\n    return f'hi {name}'\n"
INVALID_SYNTAX_FIX = "def greet(name)\n    return (\n"
FORBIDDEN_FIX = "import subprocess\n\ndef greet(name):\n    return name\n"


def _initial_state(repo="org/repo", run_id=101, max_attempts=MAX_ATTEMPTS):
    return {
        "repo_full_name": repo,
        "run_id": run_id,
        "mock_fail_type": None,
        "llm_priority": None,
        "attempt": 0,
        "max_attempts": max_attempts,
        "feedback": None,
        "pr_url": None,
    }


def _make_fake_curriculum(mastery=0.5, level="intermediate"):
    inst = MagicMock()
    inst.get_difficulty.return_value = level
    inst.get_raw_score.return_value = mastery
    return inst


class TestLangGraphWorkflow(unittest.TestCase):
    def setUp(self):
        self.env_patcher = patch.dict(os.environ, {"DRY_RUN_MODE": "false"}, clear=False)
        self.env_patcher.start()

        # Avoid creating hot_zones.json during analyzer runs
        self.hot_zone_patcher = patch("agents.analyzer.track_failure_trend", return_value=False)
        self.hot_zone_patcher.start()

        # Avoid touching mastery_scores.json during workflow runs
        self.curriculum_patcher = patch(
            "learning.curriculum.CurriculumController",
            return_value=_make_fake_curriculum(),
        )
        self.curriculum_patcher.start()

        # Avoid reading/writing episodic_patch_memory.json during fixer runs
        self.similar_patcher = patch("agents.fixer.get_similar_patches", return_value=[])
        self.similar_patcher.start()
        self.conf_patcher = patch(
            "agents.fixer.calculate_confidence",
            return_value=(0.8, "mocked confidence"),
        )
        self.conf_patcher.start()

    def tearDown(self):
        self.conf_patcher.stop()
        self.similar_patcher.stop()
        self.curriculum_patcher.stop()
        self.hot_zone_patcher.stop()
        self.env_patcher.stop()

    def _github_patches(self, file_tree=None, file_content=ORIGINAL_CODE, pr_url="https://github.com/org/repo/pull/42"):
        fake_client = MagicMock()
        fake_repo = MagicMock()
        fake_repo.default_branch = "main"
        fake_client.get_repo.return_value = fake_repo
        return [
            patch("services.github.fetch_workflow_logs", return_value="SyntaxError: expected ':'"),
            patch("services.github.get_repo_file_tree", return_value=file_tree or ["main.py"]),
            patch("services.github.get_file_content", return_value=file_content),
            patch("services.github.get_github_client", return_value=fake_client),
            patch("agents.pr_agent.create_branch"),
            patch("agents.pr_agent.modify_file"),
            patch("agents.pr_agent.create_pull_request", return_value=pr_url),
        ]

    def test_pass_on_first_try(self):
        judge_prompts = []

        def fake_judge_llm(prompt_text):
            judge_prompts.append(prompt_text)
            return json.dumps({"score": 0.9, "explanation": "Minimal and exact fix."})

        patches = self._github_patches()
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch("agents.fixer.query_llm", side_effect=[VALID_FIX, "Added missing colon."]),
            patch("agents.judge.query_llm", side_effect=fake_judge_llm),
            patch("agents.pr_agent.query_llm", return_value="PR title and body"),
        ):
            result = workflow_graph.invoke(_initial_state())

        self.assertEqual(result["attempt"], 1)
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["judge_score"], 0.9)
        self.assertEqual(result["pr_url"], "https://github.com/org/repo/pull/42")
        mock_create_pr.assert_called_once()
        # Judge must receive both original code and proposed fix
        self.assertEqual(len(judge_prompts), 1)
        self.assertIn(ORIGINAL_CODE, judge_prompts[0])
        self.assertIn(VALID_FIX.strip(), judge_prompts[0])

    def test_pass_after_check_retry_passes_feedback(self):
        fixer_prompts = []

        def fake_fixer_llm(prompt_text, llm_priority=None):
            fixer_prompts.append(prompt_text)
            if "Explain the changes" in prompt_text:
                return "Fixed syntax error."
            if len([p for p in fixer_prompts if "Explain the changes" not in p]) == 1:
                return INVALID_SYNTAX_FIX
            return VALID_FIX

        patches = self._github_patches()
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch("agents.fixer.query_llm", side_effect=fake_fixer_llm),
            patch(
                "agents.judge.query_llm",
                return_value=json.dumps({"score": 0.85, "explanation": "Good fix."}),
            ) as mock_judge,
            patch("agents.pr_agent.query_llm", return_value="PR body"),
        ):
            result = workflow_graph.invoke(_initial_state())

        self.assertEqual(result["attempt"], 2)
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["pr_url"], "https://github.com/org/repo/pull/42")
        mock_judge.assert_called_once()  # skipped judge on failed check
        mock_create_pr.assert_called_once()

        gen_prompts = [p for p in fixer_prompts if "Explain the changes" not in p]
        self.assertEqual(len(gen_prompts), 2)
        self.assertIn("[PREVIOUS ATTEMPT FEEDBACK]", gen_prompts[1])
        self.assertIn("Validation check failed", gen_prompts[1])

    def test_pass_after_judge_retry_passes_feedback(self):
        fixer_prompts = []
        judge_replies = [
            json.dumps({"score": 0.2, "explanation": "Missed edge case for empty name."}),
            json.dumps({"score": 0.8, "explanation": "Handles empty name properly."}),
        ]

        def fake_fixer_llm(prompt_text, llm_priority=None):
            fixer_prompts.append(prompt_text)
            if "Explain the changes" in prompt_text:
                return "Updated greet function."
            return VALID_FIX

        patches = self._github_patches()
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch("agents.fixer.query_llm", side_effect=fake_fixer_llm),
            patch("agents.judge.query_llm", side_effect=judge_replies) as mock_judge,
            patch("agents.pr_agent.query_llm", return_value="PR body"),
        ):
            result = workflow_graph.invoke(_initial_state())

        self.assertEqual(result["attempt"], 2)
        self.assertEqual(result["judge_score"], 0.8)
        self.assertEqual(result["pr_url"], "https://github.com/org/repo/pull/42")
        self.assertEqual(mock_judge.call_count, 2)
        mock_create_pr.assert_called_once()

        gen_prompts = [p for p in fixer_prompts if "Explain the changes" not in p]
        self.assertEqual(len(gen_prompts), 2)
        self.assertIn("Missed edge case for empty name.", gen_prompts[1])

    def test_give_up_after_three_judge_rejections(self):
        patches = self._github_patches()
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch(
                "agents.fixer.query_llm",
                side_effect=lambda prompt, llm_priority=None: (
                    "Explainer" if "Explain the changes" in prompt else VALID_FIX
                ),
            ),
            patch(
                "agents.judge.query_llm",
                return_value=json.dumps({"score": 0.1, "explanation": "Still broken."}),
            ) as mock_judge,
        ):
            result = workflow_graph.invoke(_initial_state())

        self.assertEqual(result["attempt"], 3)
        self.assertEqual(mock_judge.call_count, 3)
        self.assertIsNone(result.get("pr_url"))
        mock_create_pr.assert_not_called()

    def test_give_up_after_three_check_failures(self):
        patches = self._github_patches()
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch(
                "agents.fixer.query_llm",
                side_effect=lambda prompt, llm_priority=None: (
                    "Explainer" if "Explain the changes" in prompt else FORBIDDEN_FIX
                ),
            ),
            patch("agents.judge.query_llm") as mock_judge,
        ):
            result = workflow_graph.invoke(_initial_state())

        self.assertEqual(result["attempt"], 3)
        self.assertFalse(result["is_valid"])
        mock_judge.assert_not_called()
        self.assertIsNone(result.get("pr_url"))
        mock_create_pr.assert_not_called()

    def test_unreadable_judge_reply_is_rejected(self):
        analysis = {"error": "SyntaxError", "why": "Missing colon"}
        fix_data = {"file_path": "main.py", "content": VALID_FIX}

        for bad_reply in [
            "Looks great to me!",
            json.dumps({"explanation": "Missing score key"}),
            json.dumps({"score": True, "explanation": "Bool score"}),
            json.dumps({"score": 1.5, "explanation": "Out of range"}),
        ]:
            with patch("agents.judge.query_llm", return_value=bad_reply):
                score, reason = judge_module.evaluate_patch(
                    analysis, fix_data, mastery_score=0.5, original_code=ORIGINAL_CODE
                )
            self.assertEqual(score, 0.0, f"Expected rejection for reply: {bad_reply}")
            self.assertIn("could not be parsed", reason)

        # In the workflow, unreadable judge replies should retry 3 times and open no PR
        patches = self._github_patches()
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch(
                "agents.fixer.query_llm",
                side_effect=lambda prompt, llm_priority=None: (
                    "Explainer" if "Explain the changes" in prompt else VALID_FIX
                ),
            ),
            patch("agents.judge.query_llm", return_value="not json at all") as mock_judge,
        ):
            result = workflow_graph.invoke(_initial_state())

        self.assertEqual(result["attempt"], 3)
        self.assertEqual(mock_judge.call_count, 3)
        self.assertEqual(result["judge_score"], 0.0)
        self.assertIsNone(result.get("pr_url"))
        mock_create_pr.assert_not_called()

    def test_requirements_txt_fix_skips_python_checks(self):
        req_fix = "flask>=3.0.0\nrequests==2.31.0\n"
        with (
            patch("agents.validator.check_hallucinations_with_reason") as mock_halluc,
            patch("agents.validator.run_in_sandbox") as mock_sandbox,
        ):
            valid, reason = validator_module.validate_fix_with_reason(
                {"file_path": "requirements.txt", "content": req_fix}
            )
            self.assertTrue(valid)
            self.assertEqual(reason, "")
            mock_halluc.assert_not_called()
            mock_sandbox.assert_not_called()

            empty_valid, empty_reason = validator_module.validate_fix_with_reason(
                {"file_path": "requirements.txt", "content": "   \n"}
            )
            self.assertFalse(empty_valid)
            self.assertIn("Empty fix content", empty_reason)

        req_analysis = json.dumps(
            {
                "priority": "MEDIUM",
                "confidence": 0.9,
                "file_path": "requirements.txt",
                "error": "ModuleNotFoundError: No module named 'requests'",
                "why": "requests missing from requirements.txt",
                "failure_category": "MissingDependency",
            }
        )
        patches = self._github_patches(
            file_tree=["requirements.txt", "main.py"],
            file_content="flask>=3.0.0\n",
            pr_url="https://github.com/org/repo/pull/77",
        )
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=req_analysis),
            patch("agents.fixer.query_llm", side_effect=[req_fix, "Added requests pin."]),
            patch(
                "agents.judge.query_llm",
                return_value=json.dumps({"score": 0.92, "explanation": "Correct dependency added."}),
            ),
            patch("agents.pr_agent.query_llm", return_value="PR body"),
            patch("agents.validator.run_in_sandbox") as mock_sandbox,
        ):
            result = workflow_graph.invoke(_initial_state(run_id=202))

        self.assertEqual(result["attempt"], 1)
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["pr_url"], "https://github.com/org/repo/pull/77")
        mock_sandbox.assert_not_called()
        mock_create_pr.assert_called_once()

    def test_closed_pr_feedback_not_saved_as_accepted(self):
        pr_url = "https://github.com/org/repo/pull/99"
        with tempfile.TemporaryDirectory() as tmpdir:
            kb_path = os.path.join(tmpdir, "episodic_patch_memory.json")
            orig_file = episodic_memory.KNOWLEDGE_BASE_FILE
            orig_metadata = episodic_memory.metadata
            orig_index = episodic_memory.index
            try:
                import faiss

                episodic_memory.KNOWLEDGE_BASE_FILE = kb_path
                episodic_memory.metadata = []
                episodic_memory.index = faiss.IndexFlatL2(768)

                episodic_memory.save_patch_memory(
                    error="SyntaxError: expected ':'",
                    patch=VALID_FIX,
                    reward=0.9,
                    failure_category="SyntaxError",
                    pr_url=pr_url,
                    model_used="mock-gemma-4",
                )
                self.assertTrue(episodic_memory.metadata[0]["accepted"])

                grader.update_reward(pr_url, "closed")

                self.assertEqual(episodic_memory.metadata[0]["reward"], 0.0)
                self.assertFalse(episodic_memory.metadata[0]["accepted"])

                with open(kb_path, "r") as f:
                    saved = json.load(f)
                self.assertEqual(saved[0]["reward"], 0.0)
                self.assertFalse(saved[0]["accepted"])
            finally:
                episodic_memory.KNOWLEDGE_BASE_FILE = orig_file
                episodic_memory.metadata = orig_metadata
                episodic_memory.index = orig_index

    def test_handle_workflow_failure_signature_and_output(self):
        sig = inspect.signature(orchestrator.handle_workflow_failure)
        self.assertEqual(
            list(sig.parameters.keys()),
            ["repo_full_name", "run_id", "mock_fail_type", "llm_priority"],
        )
        self.assertIsNone(sig.parameters["mock_fail_type"].default)
        self.assertIsNone(sig.parameters["llm_priority"].default)

        patches = self._github_patches(pr_url="https://github.com/org/repo/pull/55")
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6],
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch("agents.fixer.query_llm", side_effect=[VALID_FIX, "Added colon."]),
            patch(
                "agents.judge.query_llm",
                return_value=json.dumps({"score": 0.88, "explanation": "Clean fix."}),
            ),
            patch("agents.pr_agent.query_llm", return_value="PR body"),
            patch("agents.orchestrator.save_patch_memory") as mock_save,
            patch("agents.orchestrator.CurriculumController", return_value=_make_fake_curriculum()),
        ):
            pr_url = orchestrator.handle_workflow_failure("org/repo", 101)

        self.assertEqual(pr_url, "https://github.com/org/repo/pull/55")
        mock_save.assert_called_once()

        # When exhausted, returns None and logs failure
        with (
            patches[0],
            patches[1],
            patches[2],
            patches[3],
            patches[4],
            patches[5],
            patches[6] as mock_create_pr,
            patch("agents.analyzer.query_llm", return_value=ANALYSIS_JSON),
            patch(
                "agents.fixer.query_llm",
                side_effect=lambda prompt, llm_priority=None: (
                    "Explainer" if "Explain the changes" in prompt else FORBIDDEN_FIX
                ),
            ),
            patch("agents.orchestrator.save_patch_memory") as mock_save_fail,
            patch("agents.orchestrator.CurriculumController", return_value=_make_fake_curriculum()),
            patch("learning.env_monitor.log_failure") as mock_log_failure,
        ):
            pr_url = orchestrator.handle_workflow_failure("org/repo", 102)

        self.assertIsNone(pr_url)
        mock_create_pr.assert_not_called()
        mock_save_fail.assert_called_once()
        mock_log_failure.assert_called_once()

    def test_github_helpers_raise_without_token(self):
        from services import github

        with patch("services.github.get_github_client", return_value=None):
            with self.assertRaises(ValueError):
                github.get_repo_file_tree("org/repo")
            with self.assertRaises(ValueError):
                github.get_file_content("org/repo", "main.py")
            with self.assertRaises(ValueError):
                github.create_branch("org/repo", "main", "fix/workflow-1")
            with self.assertRaises(ValueError):
                github.modify_file("org/repo", "main.py", "fix/workflow-1", "x = 1", "msg")
            with self.assertRaises(ValueError):
                github.create_pull_request("org/repo", "title", "fix/workflow-1", "main", "body")
            with self.assertRaises(ValueError):
                github.create_issue("org/repo", "title", "body")

    def test_analyzer_raises_on_unparseable_output(self):
        from agents.analyzer import analyze_logs

        with (
            patch("services.github.get_repo_file_tree", return_value=["main.py"]),
            patch("agents.analyzer.query_llm", return_value="not valid json"),
        ):
            with self.assertRaises(ValueError):
                analyze_logs("some traceback", "org/repo")

    def test_webhook_ignores_fix_workflow_branch_failure(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from routes.webhooks import router as webhook_router

        test_app = FastAPI()
        test_app.include_router(webhook_router)
        client = TestClient(test_app)

        payload = {
            "action": "completed",
            "repository": {"full_name": "org/repo"},
            "workflow_run": {
                "id": 404,
                "status": "completed",
                "conclusion": "failure",
                "head_branch": "fix/workflow-123",
            },
        }
        with (
            patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": ""}, clear=False),
            patch("agents.orchestrator.handle_workflow_failure") as mock_handler,
        ):
            resp = client.post(
                "/webhook/github",
                json=payload,
                headers={"X-GitHub-Event": "workflow_run"},
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ignored")
        mock_handler.assert_not_called()


if __name__ == "__main__":
    unittest.main()


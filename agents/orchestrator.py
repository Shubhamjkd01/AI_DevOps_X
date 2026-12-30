import logging
import time
from learning.episodic_memory import save_patch_memory
from learning.curriculum import CurriculumController
from workflow.graph import MAX_ATTEMPTS, workflow_graph

logger = logging.getLogger(__name__)


def handle_workflow_failure(repo_full_name: str, run_id: int, mock_fail_type: str = None, llm_priority: str = None):
    """
    Orchestrates the enterprise agents via the LangGraph workflow to handle a workflow failure.
    """
    start_time = time.time()
    logger.info(f"Orchestrator: Handling workflow failure for {repo_full_name} run {run_id}")
    try:
        initial_state = {
            "repo_full_name": repo_full_name,
            "run_id": run_id,
            "mock_fail_type": mock_fail_type,
            "llm_priority": llm_priority,
            "attempt": 0,
            "max_attempts": MAX_ATTEMPTS,
            "feedback": None,
            "pr_url": None,
        }
        final_state = workflow_graph.invoke(initial_state)

        curriculum = CurriculumController()
        analysis = final_state.get("analysis") or {}
        category = final_state.get("category") or analysis.get("failure_category", "syntax")
        fix_data = final_state.get("fix_data") or {}
        is_valid = final_state.get("is_valid", False)
        judge_score = final_state.get("judge_score", 0.0)
        attempts = final_state.get("attempt", 0)
        pr_url = final_state.get("pr_url")

        if pr_url:
            time_to_fix = round(time.time() - start_time, 2)
            logger.info(
                f"Orchestrator: Process complete. PR created: {pr_url} "
                f"(Attempts: {attempts}, Time to Fix: {time_to_fix}s)"
            )
            save_patch_memory(
                analysis.get("error", "unknown error"),
                fix_data.get("content", ""),
                reward=judge_score,
                failure_category=category,
                pr_url=pr_url,
            )
            curriculum.update_mastery(category, success=True)
            return pr_url

        logger.warning(
            f"Orchestrator: Fix failed validation or judge after {attempts} attempt(s). Aborting PR."
        )
        save_patch_memory(
            analysis.get("error", "unknown error"),
            fix_data.get("content", ""),
            reward=0.0,
            failure_category=category,
        )
        curriculum.update_mastery(category, success=False)

        from learning.env_monitor import log_failure

        log_failure(
            error_reason=analysis.get("error", "unknown error"),
            command_tried="orchestrator_fix_attempt",
            error_response=(
                f"Attempts: {attempts}, Judge Score: {judge_score}, "
                f"Sandbox Valid: {is_valid}, Feedback: {final_state.get('feedback')}"
            ),
        )
        return None

    except Exception as e:
        error_msg = str(e)
        logger.error(f"Orchestrator: Agent execution crashed! Fault Tolerance Active. Reason: {error_msg}")
        save_patch_memory(f"SYSTEM_CRASH_OR_TIMEOUT: {error_msg}", "N/A", reward=0.0, failure_category="Unknown")
        raise

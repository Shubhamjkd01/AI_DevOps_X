import logging
import os

from workflow.state import WorkflowState

logger = logging.getLogger(__name__)


def get_logs(state: WorkflowState) -> dict:
    """Step 1: Fetch CI/CD failure logs from GitHub."""
    from services.github import fetch_workflow_logs

    logs = fetch_workflow_logs(
        state["repo_full_name"],
        state["run_id"],
        state.get("mock_fail_type"),
    )
    return {"logs": logs}


def analyze(state: WorkflowState) -> dict:
    """Step 2: Analyze logs and load curriculum difficulty/mastery."""
    from agents.analyzer import analyze_logs
    from learning.curriculum import CurriculumController

    analysis = analyze_logs(state["logs"], state["repo_full_name"])
    curriculum = CurriculumController()
    category = analysis.get("failure_category", "syntax")
    curriculum_level = curriculum.get_difficulty(category)
    mastery_score = curriculum.get_raw_score(category)

    logger.info(
        f"Workflow: Adapting to Curriculum Level: {curriculum_level} for category {category}"
    )
    return {
        "analysis": analysis,
        "category": category,
        "curriculum_level": curriculum_level,
        "mastery_score": mastery_score,
    }


def write_fix(state: WorkflowState) -> dict:
    """Step 3: Generate a code fix, passing prior feedback when retrying."""
    from agents.fixer import generate_fix

    attempt = state.get("attempt", 0) + 1
    feedback = state.get("feedback")

    if feedback:
        logger.info(f"Workflow: Attempt {attempt} with retry feedback: {feedback}")
    else:
        logger.info(f"Workflow: Attempt {attempt} generating initial fix")

    fix_data = generate_fix(
        state["analysis"],
        state["repo_full_name"],
        state.get("llm_priority"),
        state.get("curriculum_level", "warmup"),
        feedback=feedback,
    )
    original_code = fix_data.get("original_code", state.get("original_code", ""))
    return {
        "attempt": attempt,
        "fix_data": fix_data,
        "original_code": original_code,
    }


def check(state: WorkflowState) -> dict:
    """Step 4: Validate the generated fix (Python syntax/sandbox for .py files; non-empty otherwise)."""
    from agents.validator import validate_fix_with_reason

    is_valid, reason = validate_fix_with_reason(state["fix_data"])
    if is_valid:
        return {"is_valid": True, "validation_error": None}

    logger.warning(f"Workflow: Check failed on attempt {state.get('attempt', 0)}: {reason}")
    return {
        "is_valid": False,
        "validation_error": reason,
        "feedback": f"Validation check failed: {reason}",
    }


def judge(state: WorkflowState) -> dict:
    """Step 5: Evaluate the fix against the original code with the LangChain judge."""
    from agents.judge import evaluate_patch

    judge_score, judge_explanation = evaluate_patch(
        state["analysis"],
        state["fix_data"],
        state.get("mastery_score", 0.0),
        original_code=state.get("original_code", ""),
    )
    logger.info(
        f"Workflow: 3-Tier LLM Judge Score: {judge_score} | Reason: {judge_explanation}"
    )

    updated_fix_data = dict(state["fix_data"])
    updated_fix_data["explanation"] = (
        f"{updated_fix_data.get('explanation', '')}\n\n[Judge Evaluation: {judge_explanation}]"
    )

    updates = {
        "fix_data": updated_fix_data,
        "judge_score": judge_score,
        "judge_explanation": judge_explanation,
    }
    if judge_score < 0.5:
        updates["feedback"] = (
            f"Judge rejected the patch (score {judge_score:.2f}): {judge_explanation}"
        )
    else:
        updates["feedback"] = None
    return updates


def open_pr(state: WorkflowState) -> dict:
    """Step 6: Open a Pull Request (or return dry-run URL when DRY_RUN_MODE is enabled)."""
    from agents.pr_agent import create_fix_pr

    if os.getenv("DRY_RUN_MODE", "false").lower() == "true":
        logger.info("DRY_RUN_MODE enabled: Skipping PR creation. Simulating success.")
        return {"pr_url": "http://localhost:8080/dashboard#dry-run"}

    pr_url = create_fix_pr(
        state["repo_full_name"],
        state["fix_data"],
        state["run_id"],
    )
    return {"pr_url": pr_url}


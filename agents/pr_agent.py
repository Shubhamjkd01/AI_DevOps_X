from services.llm import query_llm
from services.github import create_pull_request, create_branch, modify_file
import logging

logger = logging.getLogger(__name__)

def create_fix_pr(repo_full_name: str, fix_data: dict, run_id: int) -> str:
    """
    Generates a PR description and orchestrates GitHub API calls to create the PR.
    """
    logger.info("PR Agent: Preparing pull request...")
    prompt = f"PR Agent: Write a PR title and description for this fix: {fix_data['explanation']}"
    llm_response = query_llm(prompt)
    
    from services.github import get_github_client
    g = get_github_client()
    if not g:
        raise ValueError("GITHUB_TOKEN is missing")
    repo = g.get_repo(repo_full_name)
    base_branch = repo.default_branch
        
    new_branch = f"fix/workflow-{run_id}"
    
    create_branch(repo_full_name, base_branch, new_branch)
    
    modified_code = fix_data["content"] + f"\n\n# AI Webhook Automated Fix Run ID: {run_id}"
    modify_file(repo_full_name, fix_data["file_path"], new_branch, modified_code, f"Automated fix by Agent for {run_id}")
    
    from services.llm import get_last_model_used
    model_used = fix_data.get("model_used") or get_last_model_used()
    
    # Build PR body
    reason = fix_data.get("explanation", "Identified issue in logs")
    priority = fix_data.get("priority", "HIGH")
    conf_math = fix_data.get("conf_reason", "")
    confidence_score = fix_data.get('confidence', 0.85)
    
    confidence_display = f"\n\n### Fixed by {model_used}\n"
    confidence_display += f"**Model:** `{model_used}` (Google Gemma 4)\n"
    confidence_display += f"**Priority:** {priority}\n"
    confidence_display += f"**Fix Summary:** Replaced `{fix_data.get('file_path')}`.\n"
    confidence_display += f"**Diff:** Review the file diff in the *Files Changed* tab.\n"
    
    confidence_display += f"**Confidence Score:** {confidence_score * 100:.0f}%\n"
    confidence_display += f"**Memory Alignment:** {conf_math}\n"
    confidence_display += f"**Explainer:** {fix_data.get('patch_explanation', reason)}\n"
    
    if fix_data.get('needs_refactor'):
        confidence_display += f"\n> **Hot Zone:** `{fix_data.get('file_path')}` has failed 3+ times recently. Consider refactoring it instead of applying repeated fixes.\n"
        
    confidence_display += f"\n**Check:** Syntax and safety checks passed for `.py` files (non-empty check for other files). No automated regression tests run.\n\n"
    
    # Route PR draft status by confidence score (human review is always required)
    if confidence_score >= 0.7:
        is_draft = False
        routing_directive = "Ready for human review (confidence >= 0.7)."
    elif confidence_score >= 0.5:
        is_draft = True
        routing_directive = "Opened as draft for human review (confidence 0.5 - 0.7)."
    else:
        is_draft = True
        routing_directive = "Opened as draft for human review (low confidence < 0.5)."

    pr_footer = "---\n"
    pr_footer += "### PR Routing\n"
    pr_footer += f"> {routing_directive}\n\n"
    pr_footer += "### Checks Performed\n"
    pr_footer += "1. Python files: AST syntax check, py_compile check, and regex safety checks.\n"
    pr_footer += "2. Other files: non-empty content check only.\n"
    pr_footer += "3. No automated regression tests or Docker sandbox execution were run.\n"

    full_body = llm_response + confidence_display + pr_footer

    pr_url = create_pull_request(repo_full_name, "Automated Fix for CI Failure", new_branch, base_branch, full_body, labels=["AI-generated"], draft=is_draft)
    
    logger.info(f"PR Agent Output: Created PR at {pr_url}")
    return pr_url

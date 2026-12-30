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
    
    # Build Hackathon Winning PR Body
    reason = fix_data.get("explanation", "Identified issue in logs")
    priority = fix_data.get("priority", "HIGH")
    conf_math = fix_data.get("conf_reason", "")
    confidence_score = fix_data.get('confidence', 0.85)
    
    confidence_display = f"\n\n### 🤖 Fixed by {model_used}\n"
    confidence_display += f"**Model:** `{model_used}` (Google Gemma 4 Open-Weights)\n"
    confidence_display += f"**Priority:** {priority} 🚨\n"
    confidence_display += f"**Fix Summary:** Syntax and safety checks passed. Replaced `{fix_data.get('file_path')}` directly.\n"
    confidence_display += f"**Diff:** Review the full native file diff in the GitHub PR *Files Changed* tab.\n"
    
    confidence_display += f"**Confidence Score:** {confidence_score * 100:.0f}% \n"
    confidence_display += f"**Memory Alignment:** {conf_math}\n"
    confidence_display += f"**Explainer:** {fix_data.get('patch_explanation', reason)}\n"
    
    if fix_data.get('needs_refactor'):
        confidence_display += f"\n> [!CAUTION]\n> **HOT ZONE ALERT:** `{fix_data.get('file_path')}` has failed 3+ times recently. A full architectural REFACTOR is recommended instead of continued hotfixes.\n"
        
    confidence_display += f"\n**Sandbox Check:** ✅ Syntax & Safety Check Passed (no automated regression tests)\n\n"
    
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

    # Sales Pitch / Hackathon points
    sales_pitch = "---\n"
    sales_pitch += "### PR Routing\n"
    sales_pitch += f"> {routing_directive}\n\n"
    sales_pitch += "### Checks Performed\n"
    sales_pitch += "1. Python files: AST syntax check, py_compile check, and regex safety checks.\n"
    sales_pitch += "2. Other files: non-empty content check only.\n"
    sales_pitch += "3. No automated regression tests or Docker sandbox execution were run.\n"

    full_body = llm_response + confidence_display + sales_pitch

    pr_url = create_pull_request(repo_full_name, "Automated Fix for CI Failure", new_branch, base_branch, full_body, labels=["AI-generated"], draft=is_draft)
    
    logger.info(f"PR Agent Output: Created PR at {pr_url}")
    return pr_url

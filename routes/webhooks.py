import os
import hmac
import hashlib
import json
from fastapi import APIRouter, Request, HTTPException
import logging

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

router = APIRouter()

@router.post("/webhook/github")
@router.post("/webhook")
async def github_webhook(request: Request):
    """
    Endpoint to receive GitHub Webhooks, specifically workflow failures.
    Secured via HMAC SHA-256 signature verification when GITHUB_WEBHOOK_SECRET is set.
    """
    event = request.headers.get("X-GitHub-Event")
    if not event:
        raise HTTPException(status_code=400, detail="Missing X-GitHub-Event header")

    body_bytes = await request.body()
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    if secret:
        signature = request.headers.get("X-Hub-Signature-256")
        if not signature:
            logger.warning("Unauthorized webhook request: Missing X-Hub-Signature-256 header")
            raise HTTPException(status_code=401, detail="Missing X-Hub-Signature-256 header")
        
        expected_sig = "sha256=" + hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, signature):
            logger.warning("Unauthorized webhook request: Invalid HMAC signature")
            raise HTTPException(status_code=401, detail="Invalid HMAC signature")

    try:
        payload = json.loads(body_bytes.decode('utf-8'))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    
    if event == "workflow_run":
        action = payload.get("action")
        workflow_run = payload.get("workflow_run", {})
        status = workflow_run.get("status")
        conclusion = workflow_run.get("conclusion")
        
        # We only care when a workflow has completed and failed
        if action == "completed" and conclusion == "failure":
            repo_name = payload.get("repository", {}).get("full_name")
            run_id = workflow_run.get("id")
            head_branch = workflow_run.get("head_branch", "")

            if head_branch.startswith("fix/workflow-"):
                logger.info(
                    f"Ignoring failed workflow {run_id} on automated fix branch '{head_branch}' to avoid a repair loop."
                )
                return {
                    "status": "ignored",
                    "reason": f"Ignored failure on branch '{head_branch}' to avoid a repair loop.",
                    "run_id": run_id,
                    "repo": repo_name,
                }

            logger.info(f"Detected failed workflow {run_id} in {repo_name}. Triggering workflow handler.")
            from agents.orchestrator import handle_workflow_failure
            import threading

            mock_fail_type = payload.get("mock_fail_type")
            llm_priority = payload.get("llm_priority")

            # Run orchestrator in the background to avoid blocking the webhook response
            thread = threading.Thread(target=handle_workflow_failure, args=(repo_name, run_id, mock_fail_type, llm_priority))
            thread.start()

            return {"status": "triggered", "run_id": run_id, "repo": repo_name}
            
    if event == "pull_request":
        action = payload.get("action")
        pr = payload.get("pull_request", {})
        merged = pr.get("merged", False)
        pr_url = pr.get("html_url")
        
        if action == "closed":
            from learning.grader import update_reward
            if merged:
                logger.info(f"PR MERGED! Reinforcing patch memory for {pr_url}")
                update_reward(pr_url, "merged")
            else:
                logger.warning(f"PR CLOSED/REJECTED! Penalizing patch memory for {pr_url}")
                update_reward(pr_url, "closed")
            return {"status": "feedback_logged", "merged": merged, "pr_url": pr_url}
        elif action == "synchronize":
            from learning.grader import update_reward
            logger.info(f"PR MODIFIED! Applying partial reward for {pr_url}")
            update_reward(pr_url, "modified")
            return {"status": "feedback_logged", "modified": True, "pr_url": pr_url}
    
    return {"status": "ignored", "reason": f"Event {event} not handled or not actionable."}

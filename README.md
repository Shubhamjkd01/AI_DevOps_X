# AI_DevOps_X

A FastAPI webhook service and LangGraph workflow that reads failed GitHub Actions logs, proposes a fix with Gemma 4, checks it, scores it with a LangChain judge, and opens a pull request for human review.

## What It Does

When GitHub sends a failed `workflow_run` webhook (excluding `fix/workflow-*` branches to avoid loops), the app runs:

`get_logs -> analyze -> write_fix -> check -> judge -> open_pr`

- If `check` fails or `judge` scores below `0.5` (or returns unreadable JSON), the workflow retries `write_fix` with the rejection reason as feedback.
- After 3 attempts, it stops without opening a PR.
- When a PR is later closed without merging, feedback updates episodic memory with `reward = 0.0` (`accepted = False`).

## How to Run

1. Install dependencies (Python 3.11+):
   ```bash
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and set:
   - `GEMMA_API_KEY` (or `GEMINI_API_KEY` / `GOOGLE_API_KEY`)
   - `GITHUB_TOKEN` (read Actions logs, create branches, update files, open PRs)
   - `GITHUB_WEBHOOK_SECRET` (optional, recommended for HMAC verification)
   - `DRY_RUN_MODE=true` (optional; skips creating real PRs)
3. Start the server (and optional local dashboard):
   ```bash
   # Backend only:
   python -m uvicorn server.app:app --host 0.0.0.0 --port 7860

   # Backend + Streamlit dashboard (http://localhost:8501):
   python run_local.py
   ```
4. Configure your GitHub repo webhook to POST `workflow_run` and `pull_request` events to `<your-url>/webhook/github`.

## Running Tests

```bash
python -m pytest -v
```

Tests mock GitHub and LLM calls and verify workflow retries, unreadable judge rejection, `requirements.txt` validation, missing-token errors, analyzer JSON errors, webhook loop prevention, closed-PR feedback, and Gemma 4 model selection.

## Key Endpoints

- `GET /` — basic status check
- `GET /health` — active and last-used model names
- `POST /webhook/github` (also `/webhook` and `/api/v1/webhook/github`) — GitHub webhook receiver
- `POST /api/v1/analyze-screenshot` — screenshot triage with Gemma 4

## Limitations

- **Syntax and safety checks only:** Python patches are checked with `ast.parse()`, `py_compile`, and regex blocks (`subprocess`, `pty`, `shutil`, `os.system`, `shutil.rmtree`). Non-Python files are only checked to be non-empty.
- **No automated test suite or regression runner:** Generated fixes are not tested against your repository's tests.
- **No Docker sandbox execution:** Validation runs in-process with a temp file, not inside an isolated container.
- **No auto-merge, rollback, or Slack/email alerts:** Every PR requires human review. Failures on `fix/workflow-*` branches are ignored rather than reverted.
- **Requires live credentials:** Missing `GITHUB_TOKEN` or failed GitHub/Gemma calls raise errors instead of faking success.
- **No real vector embeddings:** `learning/episodic_memory.py` uses deterministic SHA-256 hash vectors in FAISS for local similarity lookup.

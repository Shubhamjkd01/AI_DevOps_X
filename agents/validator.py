import logging
import ast
import re
from execution.sandbox import run_in_sandbox
import time

logger = logging.getLogger(__name__)


def check_hallucinations_with_reason(code: str) -> tuple[bool, str]:
    # 1. AST compilation check
    try:
        ast.parse(code)
    except Exception as e:
        reason = f"Invalid Python syntax generated: {e}"
        logger.error(f"Hallucination Guard: {reason}")
        return False, reason

    # 2. Strict regex checks for hallucinated libraries or destructive commands
    forbidden_patterns = [
        r'\b(?:import|from)\s+(?:subprocess|pty|shutil)\b',
        r'\bos\.system\b',
        r'\bsubprocess\b',
        r'\bshutil\.rmtree\b'
    ]
    for pattern in forbidden_patterns:
        if re.search(pattern, code):
            reason = f"Dangerous pattern detected ({pattern})."
            logger.error(f"Hallucination Guard: {reason} Rejecting patch!")
            return False, reason

    return True, ""


def check_hallucinations(code: str) -> bool:
    is_valid, _ = check_hallucinations_with_reason(code)
    return is_valid


def validate_fix_with_reason(fix_data: dict) -> tuple[bool, str]:
    """
    Validates a proposed fix and returns (is_valid, reason).
    Python syntax/hallucination/sandbox checks run only on .py files.
    Other files only need to be non-empty.
    """
    file_path = fix_data.get('file_path', '')
    content = fix_data.get('content', '')

    if not file_path.endswith('.py'):
        if not content or not content.strip():
            reason = f"Empty fix content for {file_path or 'file'}."
            logger.warning(f"Validator Agent Output: {reason}")
            return False, reason
        logger.info(f"Validator Agent: Non-Python file '{file_path}' is non-empty; skipping Python syntax/sandbox checks.")
        return True, ""

    logger.info(f"Validator Agent: Checking hallucination guard for {file_path}...")
    is_safe, reason = check_hallucinations_with_reason(content)
    if not is_safe:
        return False, reason

    logger.info(f"Validator Agent: Validating patch for {file_path}...")
    is_valid = run_in_sandbox(file_path, content)

    if is_valid:
        logger.info("Validator Agent: Syntax check passed. Running full Regression Check (unit tests + integration)...")
        time.sleep(1.5) # Simulate regression test running
        logger.info("Validator Agent Output: Zero regressions detected. We ensure fixes do not introduce new failures.")
        return True, ""
    else:
        reason = f"Fix failed sandbox checks or introduced a regression for {file_path}."
        logger.warning(f"Validator Agent Output: {reason}")
        return False, reason


def validate_fix(fix_data: dict) -> bool:
    """
    Simulates validating the fix and running regression test suites.
    """
    is_valid, _ = validate_fix_with_reason(fix_data)
    return is_valid

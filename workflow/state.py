from typing import Any, Dict, Optional, TypedDict


class WorkflowState(TypedDict, total=False):
    # Inputs
    repo_full_name: str
    run_id: int
    mock_fail_type: Optional[str]
    llm_priority: Optional[str]

    # Log & analysis context
    logs: str
    analysis: Dict[str, Any]
    category: str
    curriculum_level: str
    mastery_score: float

    # Generated fix & verification results
    original_code: str
    fix_data: Dict[str, Any]
    is_valid: bool
    validation_error: Optional[str]
    judge_score: float
    judge_explanation: str

    # Retry loop tracking
    attempt: int
    max_attempts: int
    feedback: Optional[str]

    # Output
    pr_url: Optional[str]


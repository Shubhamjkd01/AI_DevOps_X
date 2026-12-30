from langgraph.graph import END, START, StateGraph

from workflow.nodes import analyze, check, get_logs, judge, open_pr, write_fix
from workflow.state import WorkflowState

MAX_ATTEMPTS = 3


def route_after_check(state: WorkflowState) -> str:
    """Proceed to judge when check passes; otherwise retry write_fix up to max_attempts."""
    if state.get("is_valid", False):
        return "judge"
    if state.get("attempt", 0) < state.get("max_attempts", MAX_ATTEMPTS):
        return "write_fix"
    return END


def route_after_judge(state: WorkflowState) -> str:
    """Open PR when judge score >= 0.5; otherwise retry write_fix up to max_attempts."""
    if state.get("judge_score", 0.0) >= 0.5:
        return "open_pr"
    if state.get("attempt", 0) < state.get("max_attempts", MAX_ATTEMPTS):
        return "write_fix"
    return END


def build_graph():
    """Build and compile the LangGraph CI/CD remediation workflow."""
    builder = StateGraph(WorkflowState)

    builder.add_node("get_logs", get_logs)
    builder.add_node("analyze", analyze)
    builder.add_node("write_fix", write_fix)
    builder.add_node("check", check)
    builder.add_node("judge", judge)
    builder.add_node("open_pr", open_pr)

    builder.add_edge(START, "get_logs")
    builder.add_edge("get_logs", "analyze")
    builder.add_edge("analyze", "write_fix")
    builder.add_edge("write_fix", "check")
    builder.add_conditional_edges(
        "check",
        route_after_check,
        {"judge": "judge", "write_fix": "write_fix", END: END},
    )
    builder.add_conditional_edges(
        "judge",
        route_after_judge,
        {"open_pr": "open_pr", "write_fix": "write_fix", END: END},
    )
    builder.add_edge("open_pr", END)

    return builder.compile()


workflow_graph = build_graph()


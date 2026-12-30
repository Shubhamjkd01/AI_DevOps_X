import logging
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from services.llm import query_llm

logger = logging.getLogger(__name__)

JUDGE_PROMPT = ChatPromptTemplate.from_template(
    """You are the {persona}.
{rules}

--- Context ---
Original Failure: {error}
Bug Analysis: {why}

--- Original Code ---
{original_code}

--- Proposed Fix Patch ---
{proposed_fix}

Evaluate this patch by comparing it against the original code and the failure analysis.
Return ONLY a JSON object exactly like this:
{{
  "score": <float between 0.0 and 1.0>,
  "explanation": "<your text explanation>"
}}
"""
)


def _get_judge_persona(mastery_score: float) -> tuple[str, str]:
    if mastery_score < 0.3:
        return (
            "JUNIOR JUDGE",
            "You have lenient scoring. Give partial credit (e.g. 0.5) if the fix attempts the right general idea even if imperfect. Provide helpful hints about what went wrong if it's incorrect.",
        )
    if mastery_score <= 0.7:
        return (
            "SENIOR JUDGE",
            "Use standard rigorous code review expectations. Reward systematic diagnosis (+1.0). Penalize incomplete or sloppy fixes severely (0.0 to 0.4).",
        )
    return (
        "PRINCIPAL JUDGE",
        "You have extremely strict standards. Penalize any inefficiency. Reward minimal, elegant fixes. IMMEDIATELY REJECT (score 0.0) any patch that modifies code completely unrelated to the core broken lines.",
    )


def evaluate_patch(
    analysis: dict,
    fix_data: dict,
    mastery_score: float,
    original_code: str = "",
) -> tuple[float, str]:
    """
    3-Tier LLM Judge system using LangChain (prompt template, Gemma model wrapper, JSON parser).
    Determines patch quality based on progressive standards.
    Returns (score, explanation). Unreadable replies are treated as rejections (0.0).
    """
    persona, rules = _get_judge_persona(mastery_score)
    logger.info(f"3-Tier Judge Activated: Using {persona} (Mastery: {mastery_score})")

    resolved_original = original_code if original_code else fix_data.get("original_code", "")
    model = RunnableLambda(lambda prompt_value: str(query_llm(prompt_value.to_string())))
    parser = JsonOutputParser()
    chain = JUDGE_PROMPT | model | parser

    try:
        data = chain.invoke(
            {
                "persona": persona,
                "rules": rules,
                "error": analysis.get("error", ""),
                "why": analysis.get("why", ""),
                "original_code": resolved_original,
                "proposed_fix": fix_data.get("content", ""),
            }
        )
        if not isinstance(data, dict) or "score" not in data:
            raise ValueError("Judge JSON output missing required 'score' field.")
        raw_score = data["score"]
        if isinstance(raw_score, bool):
            raise ValueError("Judge 'score' must be a number, not a boolean.")
        score = float(raw_score)
        if not (0.0 <= score <= 1.0):
            raise ValueError(f"Judge score {score} is out of valid range [0.0, 1.0].")

        exp = str(data.get("explanation", "Patch evaluated by judge."))
        logger.info(f"{persona} awarded score: {score}")
        return score, exp
    except Exception as e:
        reason = f"Judge reply could not be parsed as valid JSON: {e}"
        logger.warning(f"3-Tier Judge: Treating unreadable reply as rejection. {reason}")
        return 0.0, reason

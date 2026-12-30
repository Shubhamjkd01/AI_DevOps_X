import logging

logger = logging.getLogger(__name__)


def update_reward(patch_id: str, outcome: str):
    """
    Updates episodic patch memory reward based on GitHub PR outcome.
    Closed PRs receive reward 0.0 so they are never saved as accepted.
    """
    from learning.episodic_memory import update_patch_reward

    if outcome == "merged":
        reward = 0.95
    elif outcome == "closed":
        reward = 0.0
    elif outcome == "modified":
        reward = 0.5
    else:
        reward = 0.0

    logger.info(f"PR feedback: outcome='{outcome}' -> reward={reward} for {patch_id}")
    update_patch_reward(patch_id, reward)

"""The fixed vision prompt. Changing it means re-running the scripted validation clips."""

from __future__ import annotations

from edge.state.model import ACTION_LABELS

LABEL_HELP = {
    "approach": "a person walks toward the box",
    "carry_package": "a person is holding or carrying a package",
    "place_package": "a package is put into the box",
    "remove_package": "a package is taken out of the box",
    "open_lid": "the lid is lifted open normally",
    "pull_or_pry_lid": "someone pulls, yanks or pries at the lid or its edge",
    "touch_box": "someone touches or handles the box without opening it",
    "leave": "a person walks away from the box",
    "none": "nothing relevant is visible in this frame",
}

SYSTEM_PROMPT = f"""You describe what is visible around a residential package lockbox.

You receive time-ordered frames from one short clip, plus the box's sensor state before and after.
List the visible actions in order. Use ONLY these labels:
{chr(10).join(f"- {label}: {LABEL_HELP[label]}" for label in ACTION_LABELS)}

Rules:
- Describe actions only. Do not guess who a person is, why they act, or whether they are allowed to.
- Report each action once, at the index of the first frame where it is clearly visible.
- If you cannot see an action clearly, leave it out. Use "none" only if no frame shows anything relevant.
- Respond with JSON only: {{"actions": [{{"label": "...", "frame_index": N}}, ...]}}"""


def describe_state(state: dict) -> str:
    return (
        f"package {'present' if state.get('package_present') else 'absent'}, "
        f"lid {'closed' if state.get('lid_closed', True) else 'open'}"
    )


def user_text(context: dict, n_frames: int) -> str:
    return (
        f"{n_frames} frames above, in time order (frame 0 is first).\n"
        f"Sensor state before the clip: {describe_state(context.get('before', {}))}.\n"
        f"Sensor state after the clip: {describe_state(context.get('after', {}))}.\n"
        "List the visible actions."
    )

"""Immutable slot plans for prospective Workflow reports."""

from .contracts import shape, text, timestamp


def validate_slot_plan(spec):
    """Accept legacy count-only specs or validate an explicit list of slots."""
    if "slots" not in spec:
        return
    slots = spec["slots"]
    if not isinstance(slots, list) or not slots or len(slots) != spec["sample_size"]:
        raise ValueError("slot plan must contain exactly sample_size slots")
    starts, ends = timestamp(spec["starts_at"]), timestamp(spec["ends_at"])
    ids, draws = set(), set()
    for slot in slots:
        shape(slot, ("slot_id", "draw", "target_at"))
        slot_id, draw = slot["slot_id"], slot["draw"]
        text(slot_id, "slot_id")
        if type(draw) is not int or not 1 <= draw <= 10**9:
            raise ValueError("invalid draw in slot plan")
        if slot_id in ids or draw in draws:
            raise ValueError("duplicate slot id or draw in slot plan")
        if not starts < timestamp(slot["target_at"]) <= ends:
            raise ValueError("slot target must follow study start and not exceed study end")
        ids.add(slot_id)
        draws.add(draw)


def planned_slots(protocols):
    """Index by Workflow's game/draw identity, in declaration order per study."""
    slots = {}
    for study_id, protocol in sorted(protocols.items()):
        game = protocol["game"]
        for slot in protocol["spec"].get("slots", ()):
            key = f"{game}:{slot['draw']}"
            if key in slots:
                raise ValueError(f"draw {key} is already assigned to a study slot")
            slots[key] = {**slot, "study_id": study_id, "game": game}
    return slots


def _slot_status(slot, now, forecast, attempt, trial, exclusion, cancellation):
    if forecast is not None:
        if (forecast.get("study_id") != slot["study_id"] or not forecast.get("target_at")
                or timestamp(forecast["target_at"]) != timestamp(slot["target_at"])):
            return "EXCLUDED", "FORECAST_DOES_NOT_MATCH_SLOT"
        if cancellation is not None:
            return "CANCELLED", "CANCELLED_BY_USER"
        if exclusion is not None:
            return "EXCLUDED", exclusion["reason"]
        if trial is not None:
            if trial.get("source_conflict"):
                return "EXCLUDED", "OUTCOME_SOURCE_CONFLICT"
            return "SCORED", "OUTCOME_EVALUATED"
        return "PENDING_OUTCOME", "MISSING_OUTCOME"

    if attempt and attempt.get("reason"):
        return "EXCLUDED", attempt["reason"]
    if now >= timestamp(slot["target_at"]):
        return "MISSED", "DEADLINE_PASSED_WITHOUT_FORECAST"
    if attempt is not None:
        return "PENDING_FORECAST", "FORECAST_ATTEMPT_INCOMPLETE"
    return "SCHEDULED", "WAITING_FOR_FORECAST"


def report_planned_slots(plans, *, now, forecasts, attempts, trials, excluded, cancellations):
    """Classify each declared slot exactly once, including absent attempts."""
    if isinstance(now, str):
        now = timestamp(now)
    rows = []
    for key, slot in plans.items():
        status, reason = _slot_status(
            slot, now, forecasts.get(key), attempts.get(key), trials.get(key),
            excluded.get(key), cancellations.get(key),
        )
        rows.append({**slot, "status": status, "reason": reason})
    return rows

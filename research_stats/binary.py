"""Offline summary of a preregistered binary series with separately audited inputs."""

from collections import Counter
import hashlib
import json

from .core import paired_summary, shape, text


INPUT_SCHEMA = "dis-time-binary-v1"
UNSCORED = (
    "UNKNOWN_OUTCOME", "MISSING_FIXATION", "MISSING_REVEAL", "METHOD_ABSTAIN",
    "PROTOCOL_VIOLATION",
)
BIT_FIELDS = ("prediction_bit", "control_bit", "target_bit")


def binary_report(data):
    """Count declared eligible bits on the original slot list, including absent rows.

    The upper bound is a sensitivity bound that assigns one hypothetical match
    to every unscored slot. Protocol violations never enter the primary count.
    External audit must determine eligibility before this calculation.
    """
    shape(data, ("schema_version", "study_id", "provenance", "slot_ids", "records"))
    if data["schema_version"] != INPUT_SCHEMA or data["provenance"] not in ("SYNTHETIC", "IMPORTED"):
        raise ValueError("unsupported binary schema/provenance")
    study_id = text(data["study_id"])
    if not isinstance(data["slot_ids"], list) or not data["slot_ids"]:
        raise ValueError("slot_ids must be a nonempty array")
    slot_ids = [text(slot_id) for slot_id in data["slot_ids"]]
    planned = set(slot_ids)
    if len(planned) != len(slot_ids):
        raise ValueError("duplicate planned slot")
    if not isinstance(data["records"], list):
        raise ValueError("records must be an array")

    records = {}
    for record in data["records"]:
        shape(record, ("slot_id", "status"), BIT_FIELDS + ("reason",))
        slot_id = text(record["slot_id"])
        if slot_id not in planned or slot_id in records:
            raise ValueError(f"duplicate or unplanned record: {slot_id}")
        status = record["status"]
        if status not in ("ELIGIBLE", *UNSCORED):
            raise ValueError(f"invalid binary slot status: {slot_id}")
        if "reason" in record:
            text(record["reason"])
        for key in BIT_FIELDS:
            if key in record and (type(record[key]) is not int or record[key] not in (0, 1)):
                raise ValueError(f"{slot_id}: {key} must be 0 or 1")
        if status == "ELIGIBLE" and not all(key in record for key in BIT_FIELDS):
            raise ValueError(f"{slot_id}: eligible slot requires forecast, control and target bits")
        records[slot_id] = record

    rows = []
    method_matches = []
    control_matches = []
    for slot_id in slot_ids:
        record = records.get(slot_id, {"slot_id": slot_id, "status": "NO_RECORD"})
        method_match = control_match = None
        if record["status"] == "ELIGIBLE":
            target = record["target_bit"]
            method_match = record["prediction_bit"] == target
            control_match = record["control_bit"] == target
            method_matches.append(method_match)
            control_matches.append(control_match)
        rows.append({**record, "method_match": method_match, "control_match": control_match})

    size = len(slot_ids)
    lower = sum(method_matches)
    unscored = size - len(method_matches)
    plan = {"schema_version": INPUT_SCHEMA, "study_id": study_id, "slot_ids": slot_ids}
    plan_bytes = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "schema_version": "dis-time-binary-report-v1",
        "study_id": study_id,
        "provenance": data["provenance"],
        "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
        "verification": "DECLARED_ELIGIBILITY_NOT_AUTHENTICATED",
        "primary": {
            "denominator": size,
            "confirmed_matches": lower,
            "observed_mismatches": len(method_matches) - lower,
            "unscored_slots": unscored,
            "possible_matches": {"lower": lower, "upper": lower + unscored},
        },
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "secondary_paired_control": paired_summary(
            [method - control for method, control in zip(method_matches, control_matches)], 1),
        "slots": rows,
        "limitations": [
            "Eligibility is declared in the input. This report verifies neither attestation nor target independence.",
            "The upper bound assigns one hypothetical match to every unscored slot without scoring it as observed.",
        ],
    }

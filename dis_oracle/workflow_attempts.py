"""Read unfinished symbolic attempts without creating or modifying a journal."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .contracts import digest
from .journal import Journal


def attempt_key(key):
    return "workflow-attempt:" + key


def read_attempts(workflow_path):
    path = Path(str(workflow_path) + ".cycles") / "cycle-v03.sqlite3"
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='entries' AND type='table'").fetchone():
            return {}
        Journal.verify_connection(db)
        records = {row["record_key"]: json.loads(row["payload"]) for row in db.execute(
            "SELECT record_key,payload FROM entries WHERE record_key LIKE 'workflow-attempt:%' "
            "OR record_key LIKE 'cycle-event:%' OR record_key LIKE 'cycle:%:registered'"
        )}

    attempts = {}
    for key, value in records.items():
        if key.startswith("workflow-attempt:"):
            request = value["request"]
            attempts[key.removeprefix("workflow-attempt:")] = {
                "game": request["game"], "draw": request["draw"], "target_at": request["target_at"],
                "study_id": request["study_id"], "request_hash": digest(request),
            }
    for key, value in records.items():
        run = value.get("run_id", "")
        if not key.startswith("cycle-event:") or not run.startswith("workflow-"):
            continue
        game, _, draw = run.removeprefix("workflow-").rpartition("-")
        if game not in ("hunt", "four_of_twenty") or not draw.isascii() or not draw.isdigit():
            continue
        identity = f"{game}:{draw}"
        if identity in attempts:
            continue
        registered = records.get(f"cycle:{digest(run)}:registered")
        attempt = {"game": game, "draw": int(draw), "study_id": None, "target_at": None}
        if registered is None:
            attempt["reason"] = "UNRECOVERABLE_REGISTRATION"
        else:
            attempt["target_at"] = registered["manifest"]["event"]["axes"][0]["deadline"]
        attempts[identity] = attempt
    return attempts

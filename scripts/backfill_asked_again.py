"""One-time backfill of ask_questions.asked_again for turns written before the vocabulary loop's PR 2.

New turns are classified when they are written; this applies the same rule (linklib.asked_again) to older follow-ups.
Preview is the default and opens the database read-only; --apply writes and reads every row back. Read the preview first:
if any listed turn is not a correction, do not apply.

    python -m scripts.backfill_asked_again --db /data/library.db
    python -m scripts.backfill_asked_again --db /data/library.db --apply
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import asked_again  # noqa: E402
from linklib.db import Library, resolve_db_path  # noqa: E402


def plan(db_path: str) -> tuple[int, list[dict]]:
    """(follow-up turns read, [{id, question, previous_id, previous, reason}] that would be marked). Read-only, and works
    on a database that does not have the new columns yet."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(ask_questions)")}
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ask_questions WHERE failed=0 ORDER BY conversation_id, turn_index, id")]
    finally:
        conn.close()
    last: dict[str, dict] = {}
    read, out = 0, []
    for r in rows:
        cid = r["conversation_id"]
        prev = last.get(cid)
        if cid and r["turn_index"] > 0:
            read += 1
            if not ("asked_again" in cols and r["asked_again"]):
                reason = asked_again.classify(r["question"], prev["question"] if prev else "")
                if reason and prev:
                    out.append({"id": r["id"], "question": r["question"], "previous_id": prev["id"],
                                "previous": prev["question"], "reason": reason})
        last[cid] = r
    return read, out


def apply(db_path: str, rows: list[dict]) -> int:
    lib = Library(db_path)
    try:
        for r in rows:
            cur = lib.conn.execute("UPDATE ask_questions SET asked_again=? WHERE id=? AND asked_again=''",
                                   (r["reason"], r["id"]))
            assert cur.rowcount == 1, f"turn {r['id']} was not updated"
        lib.conn.commit()
        for r in rows:
            got = lib.conn.execute("SELECT asked_again FROM ask_questions WHERE id=?", (r["id"],)).fetchone()[0]
            assert got == r["reason"], f"turn {r['id']} read back {got!r}"
    finally:
        lib.close()
    return len(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", help="Database path (defaults to LINKLIB_DB)")
    ap.add_argument("--apply", action="store_true", help="Write the marks (default is a read-only preview)")
    args = ap.parse_args(argv)
    path = resolve_db_path(args.db)
    read, rows = plan(path)
    print(f"Follow-up turns read: {read}. Would be marked asked again: {len(rows)}.")
    for r in rows:
        print(f"  #{r['id']} ({r['reason']}, follows #{r['previous_id']}): {r['question']}")
        print(f"      previous: {r['previous']}")
    if not args.apply:
        print("Preview only. Nothing was written. Re-run with --apply to write.")
        return 0
    print(f"Marked and read back {apply(path, rows)} turns.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

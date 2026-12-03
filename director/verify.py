"""Check a company log: python -m director.verify <entries.jsonl | log repo dir> [--signatures]

Accepts the service's entries.jsonl or a clone of the public log repo (entries/**/*.json).
--signatures also checks every entry against the signing keys the log's own attestations name
(needs ssh-keygen). Prints each entry's status, then problems or "ok".
"""
import json
import sys
from pathlib import Path

from director import entries as E


def load(path: Path) -> list[dict]:
    if path.is_dir():
        return sorted((json.loads(p.read_text()) for p in path.glob("entries/**/*.json")), key=lambda e: e["seq"])
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def main(argv: list[str]) -> int:
    log = load(Path(argv[0]))
    for seq, state in E.status(log).items():
        e = log[seq]
        print(f"{seq:>5} {e['recorded_at'][:19]} {e['kind']:<11} {e['outcome']:<8} {state:<16} {e['action']}")
    problems = E.verify_chain(log, check_signatures="--signatures" in argv)
    print("\n".join(problems) or f"ok: {len(log)} entries")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

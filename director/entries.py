"""Company log v1: one entry per thing the company itself does or attests to.

Shares its shape with the operator log (coeternal.operator.entry/v1) where the meaning is the same.
Differences: `role` (which part of the company acted) replaces operator/agent; entries are signed
by a key derived inside the TEE, so no person can sign one; an action is logged twice, an `intent`
written before it starts and a `result` written after, so a crash mid-action still leaves a trace;
model calls carry the full request, response and the provider's signed receipt in `model_call`.
There is no `basis` or `time_quality`: every entry is observed by the service at the time.
"""
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from director import sshsig
from director.canonical import hash_obj

SCHEMA = "coeternal.company.entry/v1"
NAMESPACE = "coeternal-company"
UNHASHED = ("entry_sha256", "signature")
VOCAB = {
    "kind": {"intent", "result", "attestation"},
    "operation": {"create", "update", "delete", "publish", "configure", "transfer", "pay", "share", "sign",
                  "approve", "authenticate", "deploy", "build", "run", "read", "cancel", "decide", "attest"},
    "role": {"director", "manager", "auditor", "service"},
    "outcome": {"success", "failure", "pending", "unknown", "other"},
}
RELATIONS = {"corrects", "abandons", "supersedes", "completes", "reverts"}
FIELDS = ("schema", "seq", "prev_entry_sha256", "time", "recorded_at", "kind", "operation", "action", "role",
          "system", "via", "amount", "outcome", "refers_to", "reference", "input", "output", "model_call",
          "evidence", "service", "entry_sha256", "signature")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def body_hash(entry: dict) -> str:
    return hash_obj({k: v for k, v in entry.items() if k not in UNHASHED})


def seal(entry: dict, signing_seed: bytes | None) -> dict:
    entry["entry_sha256"] = body_hash(entry)
    entry["signature"] = (sshsig.sign(signing_seed, NAMESPACE, entry["entry_sha256"].encode())
                          if signing_seed else None)
    return entry


def check_fields(entry: dict) -> list[str]:
    p, seq = [], entry.get("seq")
    if entry.get("schema") != SCHEMA:
        return [f"seq {seq}: schema is not {SCHEMA}"]
    missing = [f for f in FIELDS if f not in entry]
    extra = [f for f in entry if f not in FIELDS and not f.startswith("_")]
    if missing or extra:
        p.append(f"seq {seq}: missing {missing} extra {extra}")
    for f, allowed in VOCAB.items():
        if entry.get(f) not in allowed:
            p.append(f"seq {seq}: {f}={entry.get(f)!r} not in {sorted(allowed)}")
    r = entry.get("refers_to")
    if r is not None and (not isinstance(r, dict) or r.get("relation") not in RELATIONS
                          or not isinstance(r.get("seq"), int) or not 0 <= r["seq"] < seq):
        p.append(f"seq {seq}: bad refers_to {r!r}")
    if entry.get("kind") == "result" and r is None:
        p.append(f"seq {seq}: result without refers_to")
    return p


def ssh_verify(public_key: str, message: str, signature: str) -> bool:
    with tempfile.TemporaryDirectory() as d:
        allowed, sig = Path(d) / "allowed", Path(d) / "sig"
        allowed.write_text(f'company namespaces="{NAMESPACE}" {public_key}\n')
        sig.write_text(signature)
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", "company", "-n", NAMESPACE,
                            "-s", str(sig)], input=message.encode(), capture_output=True)
        return r.returncode == 0


def signing_keys(entries: list[dict]) -> list[str]:
    """Public keys the log itself attests to, from `attestation` entries with evidence.signing_key."""
    return [e["evidence"]["signing_key"] for e in entries
            if e.get("kind") == "attestation" and (e.get("evidence") or {}).get("signing_key")]


def verify_chain(entries: list[dict], check_signatures: bool = False) -> list[str]:
    """Return problems; empty means intact. Signature checks need ssh-keygen."""
    problems, prev = [], None
    keys = signing_keys(entries) if check_signatures else []
    for i, e in enumerate(entries):
        problems += check_fields(e)
        if body_hash(e) != e.get("entry_sha256"):
            problems.append(f"seq {e.get('seq')}: hash mismatch")
        if e.get("prev_entry_sha256") != prev or e.get("seq") != i:
            problems.append(f"seq {e.get('seq')}: broken chain")
        mc = e.get("model_call") or {}
        if mc.get("request_body") is not None and hash_obj(mc["request_body"]) != mc.get("request_sha256"):
            problems.append(f"seq {e.get('seq')}: model request hash mismatch")
        if check_signatures:
            if not e.get("signature"):
                problems.append(f"seq {e.get('seq')}: unsigned")
            elif not any(ssh_verify(k, e["entry_sha256"], e["signature"]) for k in keys):
                problems.append(f"seq {e.get('seq')}: no attested key verifies the signature")
        prev = e.get("entry_sha256")
    return problems


def status(entries: list[dict]) -> dict[int, str]:
    """Current state of each entry. An intent with no later result is `open` (in flight or interrupted)."""
    names = {"corrects": "corrected", "abandons": "abandoned", "supersedes": "superseded",
             "completes": "completed", "reverts": "reverted"}
    state = {e["seq"]: ("open" if e["kind"] == "intent" else "final") for e in entries}
    for e in entries:
        r = e.get("refers_to")
        if r:
            state[r["seq"]] = f"{names[r['relation']]} by {e['seq']}"
    return state

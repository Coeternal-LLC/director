"""The Director loop: build input, call model, record input and output.

Record format v0. Hash chain: each record carries the previous record's record_sha256,
and record_sha256 covers every other field of the record.
"""
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from director.adapters.model_openai import OpenAICompatibleModel, extract_output
from director.canonical import canonical, hash_obj, sha256_hex
from director.config import Config

RECORD_SCHEMA = "coeternal.director.record/v0"


class Director:
    def __init__(self, cfg: Config, model, sinks: list):
        self.cfg = cfg
        self.model = model
        self.sinks = sinks  # sinks[0] is the local source of truth
        self._lock = threading.Lock()  # one decision at a time keeps the chain linear

    def _charter(self) -> dict:
        text = Path(self.cfg.charter_path).read_text(encoding="utf-8")
        return {"path": Path(self.cfg.charter_path).name, "sha256": sha256_hex(text), "text": text}

    def build_input(self, request: dict, prev: dict | None) -> dict:
        return {
            "charter": self._charter(),
            "request": request,
            "prev_record_sha256": prev["record_sha256"] if prev else None,
            "prev_seq": prev["seq"] if prev else None,
        }

    @staticmethod
    def to_messages(bundle: dict) -> list[dict]:
        return [
            {"role": "system", "content": bundle["charter"]["text"]},
            {"role": "user", "content": canonical(bundle["request"]).decode("utf-8")},
        ]

    def decide(self, request: dict) -> dict:
        with self._lock:
            prev = self.sinks[0].last()
            bundle = self.build_input(request, prev)
            started = datetime.now(timezone.utc)
            call = self.model.complete(self.to_messages(bundle))
            finished = datetime.now(timezone.utc)
            output = extract_output(call["response"])

            record = {
                "schema": RECORD_SCHEMA,
                "seq": (prev["seq"] + 1) if prev else 0,
                "id": str(uuid.uuid4()),
                "created_at": finished.isoformat(),
                "started_at": started.isoformat(),
                "prev_record_sha256": bundle["prev_record_sha256"],
                "input": bundle,
                "input_sha256": hash_obj(bundle),
                "model": self.model.describe(),
                "model_request_body": call["request_body"],
                "model_response": call["response"],
                "output": output,
                "output_sha256": hash_obj(output),
                "service": {"version": self.cfg.service_version},
            }
            record["record_sha256"] = hash_obj(record)

            self.sinks[0].write(record)  # must succeed
            for sink in self.sinks[1:]:
                try:
                    sink.write(record)
                except Exception as e:  # secondary sinks never block a decision
                    record.setdefault("_sink_errors", []).append(f"{type(sink).__name__}: {e}")
            return record


def verify_chain(records: list[dict]) -> list[str]:
    """Return a list of problems; empty means the chain is intact."""
    problems, prev_hash = [], None
    for i, r in enumerate(records):
        body = {k: v for k, v in r.items() if k not in ("record_sha256",) and not k.startswith("_")}
        if hash_obj(body) != r["record_sha256"]:
            problems.append(f"seq {r.get('seq')}: record hash mismatch")
        if r["prev_record_sha256"] != prev_hash:
            problems.append(f"seq {r.get('seq')}: broken link to previous record")
        if r["seq"] != i:
            problems.append(f"seq {r.get('seq')}: expected seq {i}")
        if hash_obj(r["input"]) != r["input_sha256"] or hash_obj(r["output"]) != r["output_sha256"]:
            problems.append(f"seq {r.get('seq')}: input or output hash mismatch")
        prev_hash = r["record_sha256"]
    return problems

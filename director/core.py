"""The Director loop, writing to the company log (v1, see director/entries.py).

Each decision is two entries: an `intent` (input bundle, written before the model is called) and a
`result` (model call with receipt, and the output) that `completes` it. On startup the service
writes an `attestation` with its signing key and TEE identity whenever that identity changes.
"""
import threading
from pathlib import Path

from director import entries as E
from director.adapters.model_openai import ModelCallError, extract_output
from director.canonical import canonical, hash_obj, sha256_hex
from director.config import Config


class Director:
    def __init__(self, cfg: Config, model, sinks: list, signer=None,
                 service: dict | None = None):
        self.cfg = cfg
        self.model = model
        self.sinks = sinks  # sinks[0] is the local source of truth
        self.signer = signer  # director.signing.Signer inside the TEE; None (unsigned) elsewhere
        self.service = {"version": cfg.service_version, **(service or {})}
        self._lock = threading.Lock()  # one entry at a time keeps the chain linear

    # --- writing ---------------------------------------------------------------------------
    def _append(self, **fields) -> dict:
        prev = self.sinks[0].last()
        entry = {
            "schema": E.SCHEMA, "seq": prev["seq"] + 1 if prev else 0,
            "prev_entry_sha256": prev["entry_sha256"] if prev else None,
            "time": fields.pop("time", None) or E.now(), "recorded_at": E.now(),
            "kind": None, "operation": None, "action": None, "role": None, "system": None, "via": None,
            "amount": None, "outcome": None, "refers_to": None, "reference": None, "input": None,
            "output": None, "model_call": None, "evidence": None, "service": self.service,
        }
        entry.update(fields)
        problems = E.check_fields({**entry, "entry_sha256": "", "signatures": []})
        if problems:
            raise ValueError("; ".join(problems))
        E.seal(entry, self.signer)
        self.sinks[0].write(entry)  # must succeed
        for sink in self.sinks[1:]:
            try:
                sink.write(entry)
            except Exception as e:  # secondary sinks never block the company
                entry.setdefault("_sink_errors", []).append(f"{type(sink).__name__}: {e}")
        return entry

    def attest_startup(self, evidence: dict) -> dict | None:
        """Log the service's identity and signing key, unless the last attestation already says the same."""
        with self._lock:
            last = next((e for e in reversed(self.sinks[0].all()) if e["kind"] == "attestation"), None)
            same = lambda ev: {k: (ev or {}).get(k) for k in ("signing_keys", "app")}  # quotes differ per call
            if last and same(last["evidence"]) == same(evidence) and last["service"] == self.service:
                return None
            return self._append(kind="attestation", operation="attest", action="service identity",
                                role="service", system="company log", via="dstack", outcome="success",
                                evidence=evidence)

    # --- the Director ----------------------------------------------------------------------
    def _charter(self) -> dict:
        text = Path(self.cfg.charter_path).read_text(encoding="utf-8")
        return {"path": Path(self.cfg.charter_path).name, "sha256": sha256_hex(text), "text": text}

    @staticmethod
    def to_messages(bundle: dict) -> list[dict]:
        return [
            {"role": "system", "content": bundle["charter"]["text"]},
            {"role": "user", "content": canonical(bundle["request"]).decode("utf-8")},
        ]

    def decide(self, request: dict) -> tuple[dict, dict]:
        """Returns (intent, result)."""
        with self._lock:
            bundle = {"charter": self._charter(), "request": request}
            d = self.model.describe()
            via = d.get("base_url")
            intent = self._append(kind="intent", operation="decide", action="Director call", role="director",
                                  system=d.get("model"), via=via, outcome="pending", input=bundle,
                                  reference=hash_obj(bundle))
            try:
                call = self.model.complete(self.to_messages(bundle))
                outcome, output = "success", extract_output(call["response"])
            except ModelCallError as e:
                call, outcome, output = e.call, "failure", None
            except Exception as e:  # never leave an intent without a result if we can help it
                call, outcome, output = {"error": f"{type(e).__name__}: {e}"}, "failure", None
            result = self._append(kind="result", operation="decide", action="Director call", role="director",
                                  system=d.get("model"), via=via, outcome=outcome,
                                  time=call.get("finished_at"),
                                  refers_to={"seq": intent["seq"], "relation": "completes"},
                                  reference=call.get("receipt_id") or call.get("response_id"),
                                  output=output, model_call=call)
            return intent, result

"""OpenAI-compatible chat backend: Phala's confidential API by default, or any other such endpoint
(OpenRouter, a self-hosted router or llama.cpp server) by changing MODEL_BASE_URL.

When the endpoint issues receipts (Phala's ACI: an `x-receipt-id` header, fetched from
/aci/receipts/{id}), the signed receipt is fetched and returned with the call, so the company
log holds the provider's own proof that this request produced this response inside its TEE.
"""
import json
import time

import httpx

from director.canonical import hash_obj
from director.config import Config
from director.entries import now


class ModelCallError(Exception):
    def __init__(self, message: str, call: dict):
        super().__init__(message)
        self.call = call


class OpenAICompatibleModel:
    def __init__(self, cfg: Config, client: httpx.Client | None = None):
        self.cfg = cfg
        self.client = client or httpx.Client(timeout=cfg.model_timeout_s)

    def describe(self) -> dict:
        """Everything about the call except the secret."""
        params = {
            "reasoning_effort": self.cfg.reasoning_effort,
            "max_tokens": self.cfg.max_tokens,
            "temperature": self.cfg.temperature,
            "seed": self.cfg.seed,
        }
        if self.cfg.model_provider:
            params["provider"] = json.loads(self.cfg.model_provider)
        return {"base_url": self.cfg.model_base_url, "model": self.cfg.model_name, "params": params}

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.cfg.model_api_key:
            h["Authorization"] = f"Bearer {self.cfg.model_api_key}"
        return h

    def _receipt(self, receipt_id: str) -> tuple[dict | None, str | None]:
        """Fetch the signed receipt. It can lag the response briefly, so retry a few times."""
        url = f"{self.cfg.model_base_url.rstrip('/')}/aci/receipts/{receipt_id}"
        err = None
        for wait in (0, 1, 2, 4):
            time.sleep(wait)
            try:
                r = self.client.get(url, headers=self._headers())
                if r.status_code == 200:
                    return r.json(), None
                err = f"HTTP {r.status_code}: {r.text[:300]}"
            except httpx.HTTPError as e:
                err = f"{type(e).__name__}: {e}"
        return None, err

    def complete(self, messages: list[dict]) -> dict:
        d = self.describe()
        body = {"model": d["model"], "messages": messages, **d["params"]}
        call = {**d, "request_body": body, "request_sha256": hash_obj(body), "started_at": None,
                "finished_at": None, "http_status": None, "response": None, "response_id": None,
                "receipt_id": None, "receipt": None, "receipt_error": None, "upstream": None, "error": None}
        call["started_at"] = now()
        try:
            r = self.client.post(f"{d['base_url'].rstrip('/')}/chat/completions", json=body, headers=self._headers())
        except httpx.HTTPError as e:
            call["finished_at"], call["error"] = now(), f"{type(e).__name__}: {e}"
            raise ModelCallError(call["error"], call)
        call["finished_at"], call["http_status"] = now(), r.status_code
        try:
            call["response"] = r.json()
        except ValueError:
            call["response"] = {"raw": r.text[:5000]}
        if r.status_code != 200:
            call["error"] = f"HTTP {r.status_code}"
            raise ModelCallError(call["error"], call)
        call["response_id"] = call["response"].get("id")
        call["receipt_id"] = r.headers.get("x-receipt-id") or None
        lookup = call["receipt_id"] or (call["response_id"] if r.headers.get("x-aci-version") else None)
        if lookup:
            call["receipt"], call["receipt_error"] = self._receipt(lookup)
            call["upstream"] = upstream_from_receipt(call["receipt"])
        return call


def upstream_from_receipt(receipt: dict | None) -> dict | None:
    """Which serving route answered, from the receipt's event log (route.selected / upstream.verified)."""
    if not receipt:
        return None
    out = {}
    for ev in receipt.get("event_log") or []:
        kind = ev.get("type") or ev.get("event") or ev.get("name")
        if kind in ("route.selected", "upstream.verified"):
            out[kind] = {k: v for k, v in ev.items() if k not in ("type", "event", "name")}
    return out or None


def extract_output(response: dict) -> dict:
    """Pull answer and thinking text out of a chat completion.

    Some hosted responses put thinking inside content (<think>...</think>) instead of
    reasoning_content, so split it out when that happens. The raw response is kept too.
    """
    msg = (response.get("choices") or [{}])[0].get("message", {}) or {}
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    if not reasoning and "</think>" in content:
        head, _, tail = content.partition("</think>")
        reasoning = head.replace("<think>", "").strip()
        content = tail.strip()
    return {"content": content, "reasoning": reasoning}

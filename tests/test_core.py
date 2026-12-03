import json

import httpx

from director import entries as E
from director import signing
from director.adapters.model_openai import ModelCallError, OpenAICompatibleModel
from director.adapters.sinks import LocalJsonlSink
from director.canonical import hash_obj
from director.config import Config
from director.core import Director

SEED = b"\x07" * 32
SLH_SK = signing.new_slh_secret_key()
SIGNER = signing.Signer(SEED, SLH_SK)


class FakeModel:
    fail = False

    def describe(self):
        return {"base_url": "https://fake/v1", "model": "fake-model", "params": {}}

    def complete(self, messages):
        body = {"messages": messages}
        call = {"request_body": body, "request_sha256": hash_obj(body), "finished_at": E.now(),
                "response": {"id": "chatcmpl-1", "choices": [{"message": {"content": "<think>hmm</think>DECISION: yes"}}]},
                "response_id": "chatcmpl-1", "receipt_id": "rcpt-1", "receipt": {"receipt_id": "rcpt-1"}}
        if self.fail:
            raise ModelCallError("HTTP 500", {**call, "response": None, "error": "HTTP 500"})
        return call


def make(tmp_path, signer=SIGNER):
    charter = tmp_path / "CHARTER.md"
    charter.write_text("be good")
    cfg = Config(data_dir=str(tmp_path / "data"), charter_path=str(charter))
    return Director(cfg, FakeModel(), [LocalJsonlSink(cfg)], signer=signer, service={"app_id": "test"})


def load(tmp_path):
    return [json.loads(l) for l in (tmp_path / "data/entries.jsonl").read_text().splitlines()]


def test_intent_result_chain_and_signatures(tmp_path):
    d = make(tmp_path)
    keys = SIGNER.public_keys()
    assert d.attest_startup({"signing_keys": keys, "app": {"app_id": "test"}, "quote": "q1"})
    assert d.attest_startup({"signing_keys": keys, "app": {"app_id": "test"}, "quote": "q2"}) is None
    intent, result = d.decide({"question": "a", "context": {}})
    assert (intent["kind"], intent["outcome"], intent["seq"]) == ("intent", "pending", 1)
    assert result["refers_to"] == {"seq": 1, "relation": "completes"}
    assert result["output"] == {"content": "DECISION: yes", "reasoning": "hmm"}
    assert result["reference"] == "rcpt-1"
    log = load(tmp_path)
    assert E.verify_chain(log, check_signatures=True) == []
    assert E.status(log) == {0: "final", 1: "completed by 2", 2: "final"}


def test_failed_call_still_closes_intent(tmp_path):
    d = make(tmp_path)
    d.model.fail = True
    intent, result = d.decide({"question": "a", "context": {}})
    assert result["outcome"] == "failure" and result["output"] is None
    assert result["model_call"]["error"] == "HTTP 500"
    assert E.verify_chain(load(tmp_path)) == []


def test_tamper_and_wrong_key_detected(tmp_path):
    d = make(tmp_path)
    other = signing.Signer(b"\x08" * 32, signing.new_slh_secret_key())
    d.attest_startup({"signing_keys": other.public_keys(), "app": {}})  # not the keys that sign
    d.decide({"question": "a", "context": {}})
    log = load(tmp_path)
    problems = E.verify_chain(log, check_signatures=True)
    assert any("ssh-ed25519 key not attested" in p for p in problems)
    assert any("slh-dsa-sha2-128s key not attested" in p for p in problems)
    log[2]["output"]["content"] = "DECISION: no"
    assert any("hash mismatch" in p for p in E.verify_chain(log))


def test_each_algorithm_checked_on_its_own(tmp_path):
    d = make(tmp_path)
    d.attest_startup({"signing_keys": SIGNER.public_keys(), "app": {}})
    d.decide({"question": "a", "context": {}})
    log = load(tmp_path)
    assert E.verify_chain(log, check_signatures=True) == []
    slh = log[1]["signatures"][1]
    assert slh["alg"] == "slh-dsa-sha2-128s" and len(slh["sig"]) > 10000
    forged = dict(log[2]["signatures"][1], sig=slh["sig"])  # SLH-DSA signature from another entry
    log[2]["signatures"][1] = forged
    assert E.verify_chain(log, check_signatures=True) == [
        "seq 2: slh-dsa-sha2-128s signature invalid", "seq 2: no valid slh-dsa-sha2-128s signature"]
    log[2]["signatures"] = log[2]["signatures"][:1]  # dropping an algorithm is caught too
    assert E.verify_chain(log, check_signatures=True) == ["seq 2: no valid slh-dsa-sha2-128s signature"]


def test_slh_key_persists(tmp_path):
    path = tmp_path / "keys" / "slh.sk"
    first = signing.load_or_create_slh_key(path)
    assert signing.load_or_create_slh_key(path) == first and oct(path.stat().st_mode)[-3:] == "600"


def test_unsigned_outside_tee(tmp_path):
    d = make(tmp_path, signer=None)
    d.decide({"question": "a", "context": {}})
    log = load(tmp_path)
    assert E.verify_chain(log) == [] and all(e["signatures"] == [] for e in log)


def test_adapter_fetches_phala_receipt():
    seen = {}

    def handler(req: httpx.Request):
        if req.url.path.endswith("/chat/completions"):
            seen["body"] = json.loads(req.content)
            return httpx.Response(200, headers={"x-receipt-id": "rcpt-9", "x-aci-version": "aci/1"},
                                  json={"id": "chatcmpl-9", "choices": [{"message": {"content": "ok"}}]})
        assert req.url.path == "/v1/aci/receipts/rcpt-9"
        return httpx.Response(200, json={"receipt_id": "rcpt-9", "event_log": [
            {"type": "route.selected", "target_route_id": "phala-1"}]})

    cfg = Config(model_base_url="https://inference.example/v1", model_api_key="k")
    call = OpenAICompatibleModel(cfg, httpx.Client(transport=httpx.MockTransport(handler))).complete(
        [{"role": "user", "content": "hi"}])
    assert seen["body"]["provider"] == {"aci_verified": True}
    assert call["receipt"]["receipt_id"] == "rcpt-9" and call["upstream"]["route.selected"]["target_route_id"] == "phala-1"
    assert call["request_sha256"] == hash_obj(seen["body"])

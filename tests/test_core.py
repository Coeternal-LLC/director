from director.adapters.sinks import LocalJsonlSink
from director.config import Config
from director.core import Director, verify_chain


class FakeModel:
    def describe(self):
        return {"backend": "fake", "model": "fake", "params": {}}

    def complete(self, messages):
        return {"request_body": {"messages": messages},
                "response": {"choices": [{"message": {"content": "<think>hmm</think>DECISION: yes"}}]}}


def make(tmp_path):
    charter = tmp_path / "CHARTER.md"
    charter.write_text("be good")
    cfg = Config(data_dir=str(tmp_path / "data"), charter_path=str(charter))
    return Director(cfg, FakeModel(), [LocalJsonlSink(cfg)])


def test_chain_and_reasoning_split(tmp_path):
    d = make(tmp_path)
    r0 = d.decide({"question": "a", "context": {}})
    r1 = d.decide({"question": "b", "context": {}})
    assert r0["output"] == {"content": "DECISION: yes", "reasoning": "hmm"}
    assert r1["prev_record_sha256"] == r0["record_sha256"]
    records = [__import__("json").loads(l) for l in (tmp_path / "data/records.jsonl").read_text().splitlines()]
    assert verify_chain(records) == []


def test_tamper_detected(tmp_path):
    d = make(tmp_path)
    d.decide({"question": "a", "context": {}})
    d.decide({"question": "b", "context": {}})
    import json
    records = [json.loads(l) for l in (tmp_path / "data/records.jsonl").read_text().splitlines()]
    records[0]["output"]["content"] = "DECISION: no"
    assert verify_chain(records)

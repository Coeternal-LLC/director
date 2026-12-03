"""HTTP trigger. POST /decide with a bearer token; GET /health, /identity, /entries/latest are public."""
import hmac
import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from director import identity, sshsig
from director.adapters.model_openai import OpenAICompatibleModel
from director.adapters.sinks import GitRepoSink, LocalJsonlSink
from director.config import Config
from director.core import Director

logging.basicConfig(level=logging.INFO)
cfg = Config()
log_repo_public_key: str | None = None
signing_public_key: str | None = None
attest_error: str | None = None


def build_director(cfg: Config) -> Director:
    global log_repo_public_key, signing_public_key
    local = LocalJsonlSink(cfg)
    sinks = [local]
    if cfg.log_repo_url:
        private = cfg.log_repo_ssh_key
        if not private:
            derived = identity.log_repo_ssh_key()
            if derived:
                private, log_repo_public_key = derived
        sinks.append(GitRepoSink(cfg, local, private, log_repo_public_key))
    seed = identity.entry_signing_seed()
    signing_public_key = sshsig.public_key_line(seed, "coeternal company log") if seed else None
    app_info = identity.app_info()
    service = {"app_id": app_info.get("app_id"), "compose_hash": app_info.get("compose_hash")}
    d = Director(cfg, OpenAICompatibleModel(cfg), sinks, signing_seed=seed, service=service)
    global attest_error
    try:
        d.attest_startup(identity.evidence(signing_public_key))
    except Exception as e:  # never let attestation trouble keep the service down; report it instead
        attest_error = f"{type(e).__name__}: {e}"
        logging.exception("startup attestation failed")
    return d


director = build_director(cfg)
app = FastAPI(title="Coeternal Director", version=cfg.service_version)


class DecideRequest(BaseModel):
    question: str
    context: dict = {}


def require_token(authorization: str | None = Header(default=None)) -> None:
    if not cfg.trigger_token:
        raise HTTPException(503, "TRIGGER_TOKEN not configured")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, cfg.trigger_token):
        raise HTTPException(401, "bad token")


@app.get("/health")
def health() -> dict:
    last = director.sinks[0].last()
    return {"ok": True, "version": cfg.service_version, "model": director.model.describe(),
            "entries": (last["seq"] + 1) if last else 0}


@app.get("/identity")
def whoami() -> dict:
    """TEE app identity, the company log signing key, and the log repo deploy key to add on GitHub."""
    git = next((s for s in director.sinks if isinstance(s, GitRepoSink)), None)
    return {
        "app": identity.app_info(),
        "entry_signing_public_key": signing_public_key,
        "attest_error": attest_error,
        "log_repo": cfg.log_repo_url,
        "log_repo_deploy_public_key": log_repo_public_key,
        "log_repo_last_error": git.last_error if git else None,
    }


@app.get("/entries/latest")
def latest() -> dict:
    last = director.sinks[0].last()
    if not last:
        raise HTTPException(404, "no entries yet")
    return last


@app.post("/decide", dependencies=[Depends(require_token)])
def decide(req: DecideRequest) -> dict:
    intent, result = director.decide(req.model_dump())
    return {"intent_seq": intent["seq"], "result_seq": result["seq"], "outcome": result["outcome"],
            "entry_sha256": result["entry_sha256"], "output": result["output"],
            "receipt_id": (result["model_call"] or {}).get("receipt_id"),
            "sink_errors": intent.get("_sink_errors", []) + result.get("_sink_errors", [])}

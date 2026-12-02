"""HTTP trigger. POST /decide with a bearer token; GET /health and /records/latest are public."""
import hmac
import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from director import identity
from director.adapters.model_openai import OpenAICompatibleModel
from director.adapters.sinks import GitRepoSink, LocalJsonlSink
from director.config import Config
from director.core import Director

logging.basicConfig(level=logging.INFO)
cfg = Config()
log_repo_public_key: str | None = None


def build_director(cfg: Config) -> Director:
    global log_repo_public_key
    local = LocalJsonlSink(cfg)
    sinks = [local]
    if cfg.log_repo_url:
        private = cfg.log_repo_ssh_key
        if not private:
            derived = identity.log_repo_ssh_key()
            if derived:
                private, log_repo_public_key = derived
        sinks.append(GitRepoSink(cfg, local, private, log_repo_public_key))
    return Director(cfg, OpenAICompatibleModel(cfg), sinks)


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
            "records": (last["seq"] + 1) if last else 0}


@app.get("/identity")
def whoami() -> dict:
    """TEE app identity, plus the public key to add as a write deploy key on the log repo."""
    git = next((s for s in director.sinks if isinstance(s, GitRepoSink)), None)
    return {
        "app": identity.app_info(),
        "log_repo": cfg.log_repo_url,
        "log_repo_deploy_public_key": log_repo_public_key,
        "log_repo_last_error": git.last_error if git else None,
    }


@app.get("/records/latest")
def latest() -> dict:
    last = director.sinks[0].last()
    if not last:
        raise HTTPException(404, "no records yet")
    return last


@app.post("/decide", dependencies=[Depends(require_token)])
def decide(req: DecideRequest) -> dict:
    record = director.decide(req.model_dump())
    return {"seq": record["seq"], "record_sha256": record["record_sha256"], "output": record["output"],
            "sink_errors": record.get("_sink_errors", [])}

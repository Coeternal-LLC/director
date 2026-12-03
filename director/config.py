"""All settings come from environment variables so the same image runs anywhere."""
import os
from dataclasses import dataclass, field


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, default)
    return value if value not in ("", None) else default


@dataclass(frozen=True)
class Config:
    # Model backend (any OpenAI-compatible endpoint)
    model_base_url: str = field(default_factory=lambda: _env("MODEL_BASE_URL", "https://inference.phala.com/v1"))
    model_api_key: str | None = field(default_factory=lambda: _env("MODEL_API_KEY"))
    model_name: str = field(default_factory=lambda: _env("MODEL_NAME", "qwen/qwen3.8-27b"))
    reasoning_effort: str = field(default_factory=lambda: _env("REASONING_EFFORT", "high"))
    max_tokens: int = field(default_factory=lambda: int(_env("MAX_TOKENS", "16000")))
    temperature: float = field(default_factory=lambda: float(_env("TEMPERATURE", "0")))
    seed: int = field(default_factory=lambda: int(_env("SEED", "42")))
    model_timeout_s: float = field(default_factory=lambda: float(_env("MODEL_TIMEOUT_S", "600")))
    # JSON sent as the request's `provider` field. Phala: require verified, channel-bound TEE serving.
    # OpenRouter would take e.g. {"order":["near-ai"],"allow_fallbacks":false,"require_parameters":true}
    model_provider: str | None = field(default_factory=lambda: _env("MODEL_PROVIDER", '{"aci_verified":true}'))

    # Inputs
    charter_path: str = field(default_factory=lambda: _env("CHARTER_PATH", "/app/charter/CHARTER.md"))

    # Trigger
    trigger_token: str | None = field(default_factory=lambda: _env("TRIGGER_TOKEN"))

    # Record sinks
    data_dir: str = field(default_factory=lambda: _env("DATA_DIR", "/data"))
    log_repo_url: str | None = field(default_factory=lambda: _env("LOG_REPO_URL"))  # git@github.com:org/repo.git
    log_repo_ssh_key: str | None = field(default_factory=lambda: _env("LOG_REPO_SSH_KEY"))  # private deploy key
    log_repo_branch: str = field(default_factory=lambda: _env("LOG_REPO_BRANCH", "main"))
    git_author: str = field(default_factory=lambda: _env("GIT_AUTHOR", "Coeternal Director <director@invalid>"))

    # Provenance (set at build/deploy time)
    service_version: str = field(default_factory=lambda: _env("SERVICE_VERSION", "dev"))

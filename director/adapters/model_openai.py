"""OpenAI-compatible chat backend. Works for Phala's hosted API and a self-hosted llama.cpp server."""
import httpx

from director.config import Config


class OpenAICompatibleModel:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def describe(self) -> dict:
        """Everything about the call except the secret, for the record."""
        return {
            "backend": "openai-compatible",
            "base_url": self.cfg.model_base_url,
            "model": self.cfg.model_name,
            "params": {
                "reasoning_effort": self.cfg.reasoning_effort,
                "max_tokens": self.cfg.max_tokens,
                "temperature": self.cfg.temperature,
                "seed": self.cfg.seed,
            },
        }

    def complete(self, messages: list[dict]) -> dict:
        body = {"model": self.cfg.model_name, "messages": messages, **self.describe()["params"]}
        headers = {"Content-Type": "application/json"}
        if self.cfg.model_api_key:
            headers["Authorization"] = f"Bearer {self.cfg.model_api_key}"
        r = httpx.post(
            f"{self.cfg.model_base_url.rstrip('/')}/chat/completions",
            json=body,
            headers=headers,
            timeout=self.cfg.model_timeout_s,
        )
        r.raise_for_status()
        return {"request_body": body, "response": r.json()}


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

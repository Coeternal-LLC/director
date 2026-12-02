"""Keys derived inside the TEE from the dstack key service.

A derived key depends on the app's identity (its on-chain app contract) and the domain
string, so it is the same across redeploys and moves with whoever owns the app contract.
No human ever holds the private half.
"""
import logging
import os

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

log = logging.getLogger("director.identity")

DSTACK_SOCKET = os.environ.get("DSTACK_SOCKET", "/var/run/dstack.sock")
LOG_REPO_KEY_DOMAIN = "coeternal/director/log-repo-ssh/v1"


def in_tee() -> bool:
    return os.path.exists(DSTACK_SOCKET)


def derive_ed25519_seed(domain: str) -> bytes:
    from dstack_sdk import DstackClient

    client = DstackClient(DSTACK_SOCKET)
    try:
        return bytes(client.get_key(domain, "ed25519").key)[:32]
    except Exception as e:  # older guest agents only speak the v0 API
        log.info("v1 get_key failed (%s); trying v0", e)
        from dstack_sdk import DstackClientV0

        res = DstackClientV0(DSTACK_SOCKET).get_key(path=domain, purpose="ssh", algorithm="ed25519")
        return res.decode_key()[:32]


def ssh_keypair_from_seed(seed: bytes, comment: str) -> tuple[str, str]:
    """Return (OpenSSH private key PEM, OpenSSH public key line)."""
    key = Ed25519PrivateKey.from_private_bytes(seed)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                serialization.NoEncryption()).decode()
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH,
                                           serialization.PublicFormat.OpenSSH).decode()
    return private, f"{public} {comment}"


def log_repo_ssh_key() -> tuple[str, str] | None:
    if not in_tee():
        return None
    return ssh_keypair_from_seed(derive_ed25519_seed(LOG_REPO_KEY_DOMAIN), "coeternal-director-log")


def app_info() -> dict:
    if not in_tee():
        return {"in_tee": False}
    try:
        from dstack_sdk import DstackClient

        info = DstackClient(DSTACK_SOCKET).info()
        data = info.model_dump() if hasattr(info, "model_dump") else dict(info)
        keep = ("app_id", "instance_id", "app_name", "compose_hash", "device_id", "key_provider_info", "os_image_hash")
        return {"in_tee": True, **{k: data[k] for k in keep if k in data}}
    except Exception as e:
        return {"in_tee": True, "error": str(e)}

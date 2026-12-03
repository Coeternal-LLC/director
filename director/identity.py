"""Keys derived inside the TEE from the dstack key service.

A derived key depends on the app's identity (its on-chain app contract) and the domain
string, so it is the same across redeploys and moves with whoever owns the app contract.
No human ever holds the private half.
"""
import hashlib
import logging
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

log = logging.getLogger("director.identity")

DSTACK_SOCKET = os.environ.get("DSTACK_SOCKET", "/var/run/dstack.sock")
LOG_REPO_KEY_DOMAIN = "coeternal/director/log-repo-ssh/v1"
ENTRY_SIGNING_DOMAIN = "coeternal/company/entry-signing/v1"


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
    return ssh_keypair_from_seed(derive_ed25519_seed(LOG_REPO_KEY_DOMAIN), "coeternal-company-log")


def _plain(o):
    """JSON-safe copy: the v1 dstack API returns identity fields as bytes; render them as hex."""
    if isinstance(o, (bytes, bytearray)):
        return bytes(o).hex()
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    return o


def app_info() -> dict:
    if not in_tee():
        return {"in_tee": False}
    try:
        from dstack_sdk import DstackClient

        info = DstackClient(DSTACK_SOCKET).info()
        data = info.model_dump() if hasattr(info, "model_dump") else dict(info)
        keep = ("app_id", "instance_id", "app_name", "compose_hash", "device_id", "key_provider_info", "os_image_hash")
        return _plain({"in_tee": True, **{k: data[k] for k in keep if k in data}})
    except Exception as e:
        return {"in_tee": True, "error": str(e)}


def entry_signer(data_dir: str):
    """Signer for company log entries; only exists inside the TEE."""
    if not in_tee():
        return None
    from director import signing

    slh = signing.load_or_create_slh_key(Path(data_dir) / "keys" / f"{signing.SLH_DSA}.sk")
    return signing.Signer(derive_ed25519_seed(ENTRY_SIGNING_DOMAIN), slh)


def evidence(signing_keys: list[dict] | None) -> dict:
    """What the startup attestation records: the signing keys, the app identity, and a TEE quote
    whose report data is sha256 of the canonical signing key list, binding the keys to this
    measured workload."""
    from director.canonical import canonical

    out = {"signing_keys": signing_keys or [], "app": app_info(), "quote": None, "quote_report_data": None}
    if not (in_tee() and signing_keys):
        return out
    report_data = hashlib.sha256(canonical(signing_keys)).digest()
    out["quote_report_data"] = report_data.hex()
    try:  # v1 guest API: a versioned attestation over report_data
        from dstack_sdk import DstackClient

        out["quote"] = _plain(DstackClient(DSTACK_SOCKET).attest(report_data).attestation)
        out["quote_format"] = "dstack.attest.v1"
    except Exception as e:
        try:  # v0 guest API: a raw TDX quote
            from dstack_sdk import DstackClientV0

            out["quote"] = _plain(DstackClientV0(DSTACK_SOCKET).get_quote(report_data).quote)
            out["quote_format"] = "tdx.quote"
        except Exception as e0:
            out["quote_error"] = f"v1 {type(e).__name__}: {e}; v0 {type(e0).__name__}: {e0}"
    return out

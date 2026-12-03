"""Signing for the company log: every entry carries one signature per algorithm.

- ssh-ed25519: SSH signature format (`ssh-keygen -Y verify`), namespace coeternal-company.
  Key derived inside the TEE from the dstack key service.
- slh-dsa-sha2-128s: FIPS 205 hash-based signature (pure mode, context coeternal-company).
  It rests only on SHA-256, so it holds if elliptic curves or lattices fall. Key generated
  inside the TEE on first start and kept on the encrypted data disk.

Both public keys are bound to the TEE by the startup attestation entry. The signed message is
the entry_sha256 hex string.
"""
import base64
import subprocess
import tempfile
from pathlib import Path

from director import sshsig

NAMESPACE = "coeternal-company"
ED25519 = "ssh-ed25519"
SLH_DSA = "slh-dsa-sha2-128s"
ALGS = (ED25519, SLH_DSA)


def _slh():
    from pqcrypto.sign import slh_dsa_sha2_128s

    return slh_dsa_sha2_128s


class Signer:
    def __init__(self, ed25519_seed: bytes, slh_secret_key: bytes):
        self.ed25519_seed = ed25519_seed
        self.slh_sk = slh_secret_key
        self.slh_pk = slh_secret_key[32:]  # FIPS 205: SK = SK.seed || SK.prf || PK.seed || PK.root; PK = last 2n

    def public_keys(self) -> list[dict]:
        return [{"alg": ED25519, "public_key": sshsig.public_key_line(self.ed25519_seed)},
                {"alg": SLH_DSA, "public_key": base64.b64encode(self.slh_pk).decode()}]

    def sign(self, message: str) -> list[dict]:
        keys = {k["alg"]: k["public_key"] for k in self.public_keys()}
        slh_sig = _slh().sign(self.slh_sk, message.encode(), context=NAMESPACE.encode())
        return [{"alg": ED25519, "public_key": keys[ED25519],
                 "sig": sshsig.sign(self.ed25519_seed, NAMESPACE, message.encode())},
                {"alg": SLH_DSA, "public_key": keys[SLH_DSA], "sig": base64.b64encode(slh_sig).decode()}]


def new_slh_secret_key() -> bytes:
    _, sk = _slh().keygen()
    return sk


def load_or_create_slh_key(path: Path) -> bytes:
    """The SLH-DSA key lives on the TEE's encrypted data disk; created once, reused after."""
    if path.exists():
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    sk = new_slh_secret_key()
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(sk)
    tmp.chmod(0o600)
    tmp.rename(path)
    return sk


def verify(sig: dict, message: str) -> bool:
    alg, pub, s = sig.get("alg"), sig.get("public_key"), sig.get("sig")
    if not (alg and pub and s):
        return False
    if alg == ED25519:
        with tempfile.TemporaryDirectory() as d:
            allowed, f = Path(d) / "allowed", Path(d) / "sig"
            allowed.write_text(f'company namespaces="{NAMESPACE}" {pub}\n')
            f.write_text(s)
            r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", "company", "-n", NAMESPACE,
                                "-s", str(f)], input=message.encode(), capture_output=True)
            return r.returncode == 0
    if alg == SLH_DSA:
        try:
            _slh().verify(base64.b64decode(pub), message.encode(), base64.b64decode(s), context=NAMESPACE.encode())
            return True
        except Exception:
            return False
    return False

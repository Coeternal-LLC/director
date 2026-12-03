"""SSH signatures (the format `ssh-keygen -Y sign` makes), in pure Python, for ed25519 keys.

The company log is signed this way so its entries check with the same tool as the operator log:
  printf %s <entry_sha256> | ssh-keygen -Y verify -f allowed_signers -I company -n coeternal-company -s sig
"""
import base64
import hashlib
import struct

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def _string(b: bytes) -> bytes:
    return struct.pack(">I", len(b)) + b


def public_key_line(seed: bytes, comment: str = "") -> str:
    pub = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    return f"{pub} {comment}".strip()


def sign(seed: bytes, namespace: str, message: bytes) -> str:
    key = Ed25519PrivateKey.from_private_bytes(seed)
    raw_pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    pub_blob = _string(b"ssh-ed25519") + _string(raw_pub)
    ns, hash_alg = namespace.encode(), b"sha512"
    signed = b"SSHSIG" + _string(ns) + _string(b"") + _string(hash_alg) + _string(hashlib.sha512(message).digest())
    sig_blob = _string(b"ssh-ed25519") + _string(key.sign(signed))
    blob = (b"SSHSIG" + struct.pack(">I", 1) + _string(pub_blob) + _string(ns) + _string(b"")
            + _string(hash_alg) + _string(sig_blob))
    b64 = base64.b64encode(blob).decode()
    lines = [b64[i:i + 70] for i in range(0, len(b64), 70)]
    return "-----BEGIN SSH SIGNATURE-----\n" + "\n".join(lines) + "\n-----END SSH SIGNATURE-----\n"

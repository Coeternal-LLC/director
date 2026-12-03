import json
import subprocess

from director.adapters.sinks import GitRepoSink, LocalJsonlSink
from director.config import Config
from director.core import Director
from director.identity import ssh_keypair_from_seed
from tests.test_core import FakeModel


def test_ssh_keypair_is_deterministic():
    a = ssh_keypair_from_seed(b"\x01" * 32, "c")
    b = ssh_keypair_from_seed(b"\x01" * 32, "c")
    # OpenSSH private-key files embed a random check value, so compare the public halves
    assert a[1] == b[1] and a[1].startswith("ssh-ed25519 ") and "OPENSSH PRIVATE KEY" in a[0]


def test_git_sink_backfills_after_failed_push(tmp_path):
    remote = tmp_path / "remote.git"
    charter = tmp_path / "CHARTER.md"
    charter.write_text("be good")
    cfg = Config(data_dir=str(tmp_path / "data"), charter_path=str(charter),
                 log_repo_url=str(tmp_path / "missing.git"))
    local = LocalJsonlSink(cfg)
    git = GitRepoSink(cfg, local, None, None)
    d = Director(cfg, FakeModel(), [local, git])

    i0, r0 = d.decide({"question": "a", "context": {}})  # remote missing: push fails, decision still recorded
    assert r0["_sink_errors"]

    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git._git("remote", "set-url", "origin", str(remote))
    i1, r1 = d.decide({"question": "b", "context": {}})
    assert "_sink_errors" not in r1

    files = subprocess.run(["git", "-C", str(remote), "ls-tree", "-r", "--name-only", "main"],
                           capture_output=True, text=True, check=True).stdout.split()
    assert len(files) == 4 and all(f.startswith("entries/") for f in files)
    body = subprocess.run(["git", "-C", str(remote), "show", f"main:{sorted(files)[-1]}"],
                          capture_output=True, text=True, check=True).stdout
    assert json.loads(body)["seq"] == 3


def test_identity_bytes_become_hex():
    from director.identity import _plain
    assert _plain({"a": b"\x01\xff", "b": [b"\x00"], "c": "x"}) == {"a": "01ff", "b": ["00"], "c": "x"}

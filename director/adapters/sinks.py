"""Where company log entries go. The local JSONL file is the source of truth; other sinks copy from it."""
import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path

from director.canonical import canonical
from director.config import Config

log = logging.getLogger("director.sinks")

# GitHub's published SSH host key (https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)
GITHUB_KNOWN_HOSTS = "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n"


class LocalJsonlSink:
    """Append-only JSONL on the CVM's persistent volume."""

    def __init__(self, cfg: Config):
        self.path = Path(cfg.data_dir) / "entries.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def last(self) -> dict | None:
        if not self.path.exists():
            return None
        last_line = None
        with self.path.open("rb") as f:
            for line in f:
                if line.strip():
                    last_line = line
        return json.loads(last_line) if last_line else None

    def all(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def write(self, entry: dict) -> None:
        with self.path.open("ab") as f:
            f.write(canonical(entry) + b"\n")
            f.flush()
            os.fsync(f.fileno())


class GitRepoSink:
    """Commits each entry as its own file to a public log repo and pushes.

    Auth is a per-repo deploy key. If no key is supplied, one is derived inside the TEE,
    so no person holds it. Until that key is added to the repo, pushes fail; entries still
    land in the local JSONL and every missing one is backfilled on the next successful push.
    """

    def __init__(self, cfg: Config, local: LocalJsonlSink, private_key: str | None, public_key: str | None):
        self.cfg, self.local, self.public_key = cfg, local, public_key
        self.dir = Path(cfg.data_dir) / "log-repo"
        self.env = dict(os.environ)
        tmp = Path(tempfile.mkdtemp(prefix="director-ssh-"))
        known = tmp / "known_hosts"
        known.write_text(GITHUB_KNOWN_HOSTS)
        ssh = f"ssh -o UserKnownHostsFile={known} -o StrictHostKeyChecking=yes"
        if private_key:
            keyfile = tmp / "id_ed25519"
            keyfile.write_text(private_key.strip() + "\n")
            keyfile.chmod(0o600)
            ssh += f" -i {keyfile} -o IdentitiesOnly=yes"
        self.env["GIT_SSH_COMMAND"] = ssh
        name, _, email = cfg.git_author.partition("<")
        self.env.update(
            GIT_AUTHOR_NAME=name.strip(), GIT_COMMITTER_NAME=name.strip(),
            GIT_AUTHOR_EMAIL=email.rstrip(">").strip(), GIT_COMMITTER_EMAIL=email.rstrip(">").strip(),
        )
        self.last_error: str | None = None

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        r = subprocess.run(["git", "-C", str(self.dir), *args], env=self.env, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise RuntimeError(f"git {args[0]}: {r.stderr.strip()}")
        return r

    def _ensure_repo(self) -> None:
        if (self.dir / ".git").exists():
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        self._git("init", "-q", "-b", self.cfg.log_repo_branch)
        self._git("remote", "add", "origin", self.cfg.log_repo_url)

    def _sync_from_remote(self) -> None:
        fetch = self._git("fetch", "-q", "origin", self.cfg.log_repo_branch, check=False)
        if fetch.returncode == 0:
            self._git("reset", "-q", "--soft", f"origin/{self.cfg.log_repo_branch}")
        elif "couldn't find remote ref" not in fetch.stderr:  # empty remote is fine
            raise RuntimeError(f"fetch: {fetch.stderr.strip()}")

    def _path_for(self, entry: dict) -> Path:
        day = entry["recorded_at"][:10].replace("-", "/")
        return Path("entries") / day / f"{entry['seq']:06d}-{entry['entry_sha256'][:12]}.json"

    def write(self, entry: dict) -> None:
        """Write this entry plus any earlier ones the remote is missing, then push."""
        try:
            self._ensure_repo()
            self._sync_from_remote()
            for r in self.local.all():
                out = self.dir / self._path_for(r)
                if not out.exists():
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(json.dumps(r, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
            self._git("add", "-A", "entries")
            if self._git("diff", "--cached", "--quiet", check=False).returncode != 0:
                self._git("commit", "-q", "-m", f"entries through {entry['seq']} ({entry['entry_sha256'][:12]})")
            self._git("push", "-q", "origin", f"HEAD:{self.cfg.log_repo_branch}")
            self.last_error = None
        except Exception as e:
            self.last_error = str(e)
            log.warning("log repo sync failed; entries are safe locally and will be backfilled: %s", e)
            raise

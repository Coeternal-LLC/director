"""Where records go. The local JSONL file is the source of truth; other sinks copy from it."""
import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path

from director.canonical import canonical
from director.config import Config

log = logging.getLogger("director.sinks")


class LocalJsonlSink:
    """Append-only JSONL on the CVM's persistent volume."""

    def __init__(self, cfg: Config):
        self.path = Path(cfg.data_dir) / "records.jsonl"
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

    def write(self, record: dict) -> None:
        with self.path.open("ab") as f:
            f.write(canonical(record) + b"\n")
            f.flush()
            os.fsync(f.fileno())


class GitRepoSink:
    """Commits each record as its own file to a public log repo and pushes.

    Auth is a per-repo deploy key, so access moves with the repo if the repo moves.
    A failed push is not fatal: the commit stays local and goes out with the next push.
    """

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.dir = Path(cfg.data_dir) / "log-repo"
        self.env = dict(os.environ)
        if cfg.log_repo_ssh_key:
            keyfile = Path(tempfile.gettempdir()) / "log_repo_key"
            keyfile.write_text(cfg.log_repo_ssh_key.strip() + "\n")
            keyfile.chmod(0o600)
            self.env["GIT_SSH_COMMAND"] = f"ssh -i {keyfile} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
        name, _, email = cfg.git_author.partition("<")
        self.env.update(
            GIT_AUTHOR_NAME=name.strip(), GIT_COMMITTER_NAME=name.strip(),
            GIT_AUTHOR_EMAIL=email.rstrip(">").strip(), GIT_COMMITTER_EMAIL=email.rstrip(">").strip(),
        )
        self._ensure_clone()

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(self.dir), *args], env=self.env, check=check,
                              capture_output=True, text=True)

    def _ensure_clone(self) -> None:
        if (self.dir / ".git").exists():
            return
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "--branch", self.cfg.log_repo_branch, self.cfg.log_repo_url, str(self.dir)],
                           env=self.env, capture_output=True, text=True)
        if r.returncode != 0:  # empty repo has no branch yet
            subprocess.run(["git", "clone", self.cfg.log_repo_url, str(self.dir)], env=self.env, check=True,
                           capture_output=True, text=True)
            self._git("checkout", "-B", self.cfg.log_repo_branch)

    def write(self, record: dict) -> None:
        day = record["created_at"][:10].replace("-", "/")
        rel = Path("records") / day / f"{record['seq']:06d}-{record['record_sha256'][:12]}.json"
        out = self.dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        self._git("add", str(rel))
        self._git("commit", "-q", "-m", f"record {record['seq']} {record['record_sha256'][:12]}")
        push = self._git("push", "-q", "origin", f"HEAD:{self.cfg.log_repo_branch}", check=False)
        if push.returncode != 0:
            log.warning("log repo push failed, will retry on next record: %s", push.stderr.strip())

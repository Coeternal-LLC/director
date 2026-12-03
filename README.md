# Director

The always-on service for Coeternal's Director. Dry-run stage.

## What it does
- `POST /decide` (bearer token) with `{"question": ..., "context": {...}}`
- Calls an OpenAI-compatible model: by default Phala's confidential API, `qwen/qwen3.8-27b`, reasoning effort high, `provider: {"aci_verified": true}` so only verified TEE serving answers
- Writes the company log (below) to `/data/entries.jsonl` and, optionally, to a public log repo
- `GET /health`, `GET /identity` (TEE identity and signing key), `GET /entries/latest`

## Company log v1
One entry per thing the company does or attests to; schema `coeternal.company.entry/v1`.
Same fields and meanings as the [operator log](https://github.com/Coeternal-LLC/operator-log) where they overlap.
- `seq`, `prev_entry_sha256`, `entry_sha256`: hash chain; `entry_sha256` is sha256 over canonical JSON (sorted keys, compact separators) of every field except `entry_sha256` and `signature`
- `time`: when it happened; `recorded_at`: when the entry was written
- `kind`: `intent` (written before acting), `result` (written after; `refers_to` the intent with `completes`), `attestation`
- `operation`: same verbs as the operator log; `action`: short fixed description
- `role`: `director`, `manager`, `auditor`, `service`; this replaces the operator log's `operator` and `agent`
- `system`, `via`, `amount`, `outcome`, `refers_to`, `reference`: as in the operator log. For a model call, `reference` is the provider's receipt id
- `input`: what an intent acts on (for the Director: charter text and hash, and the request)
- `output`: what a result produced (answer and reasoning text)
- `model_call`: the full request body and its hash, the response, timing, and the provider's signed receipt with the serving route it names
- `evidence`: for attestations: the signing key, the TEE app identity, and a TDX quote whose report data is sha256 of the signing key line
- `service`: service version, app id, compose hash
- `signature`: SSH signature (namespace `coeternal-company`) over the `entry_sha256` hex string, by a key derived inside the TEE that no person holds; null when run outside a TEE
- No `basis` or `time_quality`: the service observes everything it logs, when it happens
- An intent with no result is still open: in flight, or interrupted by a crash
- Check a log: `python -m director.verify <entries.jsonl or repo clone> --signatures`

## Layout
- `director/core.py`: decision loop and log writing
- `director/entries.py`: company log format, chain and signature checks; `director/verify.py`: command line check
- `director/sshsig.py`: SSH signatures for log entries
- `director/adapters/`: model backends and record sinks; add new ones here
- `charter/`: what the Director reads as its rules (placeholder for now)
- `deploy/`: Dockerfile and Phala compose
- `tests/`

## Config
All environment variables; see `director/config.py`.

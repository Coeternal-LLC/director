# Director

The always-on service for Coeternal's Director. Dry-run stage.

## What it does
- `POST /decide` (bearer token) with `{"question": ..., "context": {...}}`
- Builds an input bundle: charter text and hash, the request, link to the previous record
- Calls an OpenAI-compatible model (default: Phala hosted `qwen/qwen3.8-27b`, reasoning effort high)
- Writes one hash-chained record per decision to `/data/records.jsonl`, and optionally commits it to a public log repo
- `GET /health`, `GET /records/latest`

## Layout
- `director/core.py`: decision loop, record format, chain check
- `director/adapters/`: model backends and record sinks; add new ones here
- `charter/`: what the Director reads as its rules (placeholder for now)
- `deploy/`: Dockerfile and Phala compose
- `tests/`

## Config
All environment variables; see `director/config.py`.

# Toolset: design

Original designs from an image model, kept by the office and referenced by id.

## Steps
- Pick the model
  - an image model on OpenRouter, so payment and data settings match the manager's
  - `DESIGN_MODEL` setting, default chosen after a small comparison
- `generate_design`
  - call the model; store the image under the data dir as `designs/<sha256>.png` with a small JSON sidecar (prompt, model, time)
  - log the prompt, model, sha256 and size; never the image bytes
  - cap per day in code (`DESIGN_DAILY_LIMIT`, default 10)
- `list_designs`, `get_design`
  - read the sidecars; `get_design` returns a link the Director and Word can open
  - serving: a read only `GET /designs/<sha256>.png` route, or upload to public storage; decide when building
- Screening before a design can be used elsewhere
  - a second model call checks for logos, brands, characters and real people; result logged with the design
- Tests with a fake image endpoint

## Open questions
- Where designs are served from, so Printify can fetch them by URL
- Whether the Director reviews designs before publication, or only in board reviews
- Licence notice: designs released under Creative Commons where anything is copyrightable

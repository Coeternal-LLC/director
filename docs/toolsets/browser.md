# Toolset: browser

A hosted browser for the few steps with no API, and a handoff to Word for steps that need a person.

## Phase 1: reading
- Client for Browser Run's REST quick actions (page text, screenshot), account and token from settings
- `read_page`: https only; returns text, truncated to a limit; page text labeled untrusted in the tool result
- `screenshot_page`: stores the image like designs do; logs the sha256 only
- Tests with a fake endpoint

## Phase 2: handoff
- A session over CDP; `Cloudflare.getLiveView` (tab mode, short expiry) and `Cloudflare.handoff` with the instructions
- The live view link goes only to Word's registered address (`BROWSER_HANDOFF_EMAIL`), by email
- Wait for `Cloudflare.handoffComplete`; log request, who was asked, outcome and reason, never the link
- Word can decline; a decline is logged as such
- Session recordings off until their retention is checked

## Rules
- Logged out wherever possible; company credentials only, never a person's own accounts
- Sites in Word's column (terms ban automation or need a human account holder) are not visited by the manager at all; that list lives with the services agreement

## Open questions
- How the manager waits: block the tool call up to the handoff timeout, or return and resume in a later task
- Where Word's column list lives so the toolset can refuse those sites in code

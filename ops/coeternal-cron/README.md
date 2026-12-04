# coeternal-cron

Cloudflare Worker that starts the company-log mirror and the ledger watcher every 10 minutes.
GitHub's own `schedule` triggers fire only a few times a day for these repos.

- Deployed as `coeternal-cron` with cron `*/10 * * * *`; `worker.js` here is the deployed source
- Secret `GH_DISPATCH_TOKEN`: fine-grained GitHub token, owner Coeternal-LLC, repos company-log and
  ledger, permission Actions: read and write only. It can start workflows; it cannot push code or
  read secrets. Set it in the Cloudflare dashboard (Workers → coeternal-cron → Settings →
  Variables and Secrets), never in this repo
- Logs: Workers → coeternal-cron → Logs

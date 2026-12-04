// coeternal-cron: starts Coeternal's GitHub workflows on a clock, because GitHub's own
// schedules for these repos fire only a few times a day. The token in GH_DISPATCH_TOKEN can only
// start workflows (fine-grained, Actions: read and write, on the repos below); it cannot push code
// or read secrets. Every run it starts shows up in that repo's Actions history.
const TARGETS = [
  { repo: "Coeternal-LLC/company-log", workflow: "mirror.yml" },
  { repo: "Coeternal-LLC/ledger", workflow: "watch-base.yml" },
];

async function dispatch(token, t) {
  const r = await fetch(`https://api.github.com/repos/${t.repo}/actions/workflows/${t.workflow}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "coeternal-cron",
    },
    body: JSON.stringify({ ref: "main" }),
  });
  return { target: `${t.repo}/${t.workflow}`, status: r.status, body: r.status === 204 ? "" : (await r.text()).slice(0, 300) };
}

export default {
  async scheduled(controller, env, ctx) {
    if (!env.GH_DISPATCH_TOKEN) {
      console.log(JSON.stringify({ error: "GH_DISPATCH_TOKEN not set" }));
      return;
    }
    const results = await Promise.all(TARGETS.map((t) => dispatch(env.GH_DISPATCH_TOKEN, t)));
    console.log(JSON.stringify({ cron: controller.cron, results }));
    if (results.some((x) => x.status !== 204)) throw new Error("dispatch failed: " + JSON.stringify(results));
  },
  async fetch() {
    return new Response("coeternal-cron: starts the company-log mirror and the ledger watcher every 10 minutes\n");
  },
};

# LinkLens — a source summarizer (Cortensor Hackathon #5)

LinkLens is a small, genuinely useful agent built with the
[OpenMinion 0.1 SDK](https://github.com/OpenMinion/openminion).
Give it an RSS/Atom feed URL and/or page URLs; it fetches the real
content with its tools and returns a short summary of what the
sources contain: 2–3 key points per source, then one short overall
takeaway paragraph.

## What it does

- `fetch_rss` — read an RSS 2.0 or Atom feed, list the newest items
  (title, link, publication date).
- `fetch_url` — fetch a web page, return cleaned text (title + body).
- The agent fetches the sources, then summarizes only what they say.
  Both tools are read-only (`min_scope="READ_ONLY"`, `idempotent=True`),
  so the agent runs without confirmation prompts.

## How to run it

```bash
python3 -m venv .venv
.venv/bin/pip install openminion httpx
OPENAI_COMPATIBLE_API_KEY=pollinations-no-key \
  .venv/bin/python linklens.py https://hnrss.org/frontpage
```

The model backend is Pollinations (keyless, OpenAI-compatible) at
`https://text.pollinations.ai/openai/v1`, configured in
`.openminion/agents.json`. The placeholder key
`pollinations-no-key` is NOT a real secret — Pollinations ignores it.
No API key, no payment, no account needed.

Pollinations' anonymous tier allows 1 reply every 45 seconds per IP
(HTTP 402 if exceeded), while the OpenMinion agent loop makes several
LLM calls per run in quick succession. So LinkLens ships a small
local throttling proxy, `pollinations_proxy.py`: point the config at
`http://127.0.0.1:8898/openai/v1` (see `.openminion/agents-proxy.json`),
start the proxy, and it spaces forwarded requests 50 seconds apart,
staying inside the free-tier limit. A full demo run takes about
6–8 minutes. The proxy is a plain rate-limit adapter — it never
exceeds the limit, it just waits.

## OpenMinion SDK workflow (what was used)

- `Agent(instructions, tools, session_id, config_path)` — the typed
  agent facade; `agent.run(message)` drives the tool loop.
- `@tool(min_scope="READ_ONLY", idempotent=True)` — declares a
  Python function as a tool the model can call; read-only tools run
  without confirmation under the default action policy.
- Project-local config `./.openminion/agents.json` (created by
  `openminion setup`) points the `openai` provider at the
  Pollinations OpenAI-compatible endpoint with model `openai`.
- `agents-proxy.json` is the same config pointed at the local
  throttling proxy, with the provider timeout raised to 180 s and the
  turn timeouts raised to 600 s (the 50 s proxy spacing plus model
  latency exceeds the SDK's default 90 s turn timeout).
- One gotcha: the host's `NO_PROXY` env var can contain IPv6 bracket
  entries that make httpx fail with `Invalid port: ':1]'`. LinkLens
  sets `NO_PROXY=localhost,127.0.0.1` itself before importing httpx.

## Building blocks tested

- SDK install from PyPI (`openminion` 0.1.26, Python 3.12.3).
- Tool declaration + tool calling (verified: the model called the
  `multiply` tool in the smoke test, and `fetch_rss` in the demo run).
- OpenAI-compatible provider config (Pollinations) + the NO_PROXY fix.
- Agent loop: fetch feed → summarize items → overall takeaway.
- Sessions: each demo run uses a fresh `session_id`; reusing a
  session re-sends the accumulated history and can push the prompt
  past Pollinations' 16,000-character free-tier limit (HTTP 413).
- The built-in freshness classifier: a "research brief" / current-news
  framing made the agent refuse ("Missing exact-date evidence").
  Reframing LinkLens as a plain summarizer — "the fetched sources
  are the evidence" — fixed it.

## What we learned

- Pollinations' anonymous tier is per-IP (100 replies/day, 1 reply
  every 45 s). A shared-IP host can already be at the limit
  (HTTP 402); a fresh egress IP fixes the daily quota, but the
  45-second rate limit still breaks the SDK's multi-call loop.
  The fix is a local throttling proxy, not a different model.
- The SDK's default 90 s turn timeout is too short when calls are
  spaced 45–50 s apart; raise it (we use 600 s).
- The OpenMinion repo must NOT be git-cloned (the clone was flagged
  by an execution-risk check — hooks can run code). Use the official
  PyPI wheel only.
- Small models (Pollinations' `openai` alias) do reliable
  tool-calling when instructions are explicit and the job is kept
  small (fetch at most 2 pages per run).

## Demo

`evidence/demo-run-5-summary.txt` — real output of a run against the
Hacker News front-page RSS feed (`https://hnrss.org/frontpage`),
run on the Simular Box via the throttling proxy. The summary lists
three real front-page items with their publication dates, then a
one-paragraph takeaway. `evidence/pollinations-proxy.log` is the
proxy request log for the run (all HTTP 200, no 402).

Demo video: [LinkLens — Cortensor Hackathon #5 demo](https://youtu.be/jxRODmaVR2E) (90 s, 1280x720) — a real recording of the demo run on 11 Dec 2026 (session `linklens-demo-video`), rendered from the asciinema cast `evidence/demo-video.cast`. The ~6-minute run is shown sped up (time-lapse, labelled in the video) because the proxy spaces model calls 50 s apart.

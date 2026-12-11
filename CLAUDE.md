# CLAUDE.md

Leyline: a Python planning engine (`src/gplanner/`, CLI `gplanner`), a React app on
Cloudflare Workers (`web/`), two n8n pipelines (`meta-n8n/`: the weekly meta and
guide matching, whose Code nodes live in `meta-n8n/guides-match/` and are built
into the workflow JSON by its `build.py`) and a Chrome extension that reads
KyoStinV's YouTube playlists for exploration tracking (`extension/`, plan in
docs/exploration-plan.md).

## Source of truth
docs/DESIGN.md is the design. Read it before starting any task. If the code needs to
differ from it, update DESIGN.md in the same commit and tell me why.
docs/endpoints.md describes the unofficial map endpoints.

## Hard rules
- Never read, print, or commit .env, web/.dev.vars or any *.har file. Secrets reach
  the Python code only through config.py, and the Worker only through its env.
  Never ask me to paste cookies or tokens into the chat.
- Only src/gplanner/hoyolab/, src/gplanner/ambr/, src/gplanner/meta/,
  src/gplanner/notion/, and src/gplanner/web/ make network calls.
  planner/ and clock.py are pure and make no network calls.
- All date and time logic lives in clock.py. Compare in UTC or server time, and
  convert to local only for display. Offsets and zones come from config.
- Notion is a one-way copy (DESIGN.md 6.2): D1 is the source of truth for
  everything I set. When Notion is configured, run writes the plan there and
  reads Notion only to find the pages to update. Never plan from a value read
  back from Notion.
- genshin.py changes monthly. Before using any genshin.py method, check the installed
  version's source or docs. Don't guess method names.
- Don't invent game data. If domain_schedule.yaml or overrides need entries you're
  not sure of, especially for regions after mid-2026, mark them TODO and ask me.

## Tests
- pytest, no live API calls by default. Live tests get @pytest.mark.live and are
  skipped unless I run them on purpose.
- Fixtures must be scrubbed: no UIDs, cookies, device IDs or nicknames.
- Web changes get Worker or UI tests in web/test/.

## Git
- Keep branches few. One branch per body of work, not per step: all stages of a
  milestone, or a group of related features, go on one branch, with the fixes and
  docs that belong to them. Named feat/..., fix/..., docs/... or chore/...
  after the area (e.g. feat/exploration), not the step.
- Start a new branch only for work unrelated to the open one, or for a fix that has
  to merge before it. Don't stack a new branch on an unmerged one; add to it instead.
- Inside a branch, keep small commits with conventional commit messages, one per
  stage or step, so the PR still reads in order.
- Planning numbers (milestone, stage and open-question numbers) stay out of commit
  messages, PR titles and descriptions, and code comments. DESIGN.md may use them.
- Run git status and show me the staged files before every commit.
- Push only when I ask. The repo is public, so I review first.
- I open and merge PRs myself. When a branch is ready, give me a PR title and a
  short markdown description of what changed and how it was tested.

## Commands
Python, from the repo root:
- pip install -e ".[dev]"
- pytest
- ruff check . && ruff format --check .

Web, from web/:
- npm ci
- npm run typecheck
- npm test (Worker and UI tests; set NODE_ENV=test if the UI tests fail locally)
- npm run build

Extension, from extension/:
- npm ci (the PC has NODE_ENV=production set, so use npm ci --include=dev locally)
- npm run typecheck
- npm test
- npm run build (load extension/dist/ unpacked in Chrome)

The extension only reads the YouTube pages you open and talks only to your Worker.
It never fetches other YouTube pages in the background. Its test fixtures are
synthetic page data, never a saved page from a signed-in account.

## Done means
Tests and ruff pass, and for changes under web/ or extension/ their typecheck,
tests and build pass too. DESIGN.md matches the code. For a milestone in DESIGN.md section 16, its
"Done when" column is met, and any open question from section 15 you resolved is
updated there.

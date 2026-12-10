# AI Daily — Autonomous Daily AI Intelligence Publication

A lightweight, autonomous editorial agent that gathers AI developments from 32
sources, synthesizes a daily reading with an LLM, verifies it, and publishes a
static website via GitHub Pages. One command runs the whole pipeline:

```bash
python main.py generate-post
```

Stdlib-only Python 3 (no pip packages required). Scheduling is external
(AgentOps runs the command on a schedule); there is no internal scheduler, no
server, no database, no paid services.

## Quick start

1. **Configure the LLM key.** Copy the example and add your key:

   ```bash
   cp .env.example .env
   # edit .env: META_API_KEY=...
   ```

   The key is loaded from `.env` (`META_API_KEY`, falling back to `META_API`).
   `.env` is git-ignored and never committed.

2. **Configure the site** in `config.json`: `site.base_url` (your Pages URL),
   `site.repo`, collection window, LLM model and budgets.

3. **Run the pipeline:**

   ```bash
   python main.py generate-post
   ```

   It collects, normalizes and deduplicates; analyzes and writes the edition;
   verifies citations/dates/overlap; saves `content/posts/YYYY-MM-DD-*.md`;
   rebuilds `site/`; commits and pushes; and prints one final
   `@@AGENT_RESULT {...}` JSON line for AgentOps (plus human-readable progress
   logs before it). Exit `0` = published (or already current), `1` = failure.

4. **Add the GitHub remote once**, then every run publishes itself:

   ```bash
   git remote add origin git@github.com:USER/ai-daily.git
   git push -u origin master
   ```

## How it works

| Step | Module | What happens |
|---|---|---|
| 1. Gather | `collector.py` | 32 sources via RSS/Atom, public JSON APIs and light HTML extraction; timeouts, retries, per-source error isolation, local HTTP cache in `.cache/` |
| 2. Normalize | `collector.py` | Common schema: id, source, category, title, URL, timestamps, content, content type, hash; window filter + dedup by URL then hash |
| 3. Editorial | `editor.py` | Meta Model API (`muse-spark-1.3-contributor`, base `https://api.meta.ai/v1`): cluster, rank, synthesize original analysis with inline citations; extractive fallback if the LLM is down |
| 4. Verify | `editor.py` | Citation URLs must match collected evidence; dates checked; unknown links stripped; verbatim-overlap flagged; optional LLM review pass |
| 5. Persist | `store.py` + `state/` | Processed ids/hashes, past topics, editions, last collection timestamps (JSON); editions as Markdown in `content/posts/` |
| 6. Website | `website.py` | Static HTML into `site/`: latest, archive, per-edition pages, methodology, Atom feed. Responsive, dark-mode aware |
| 7. Publish | `publisher.py` | `git add/commit/push`; edition counts as published only after push succeeds; otherwise everything stays local for recovery |

Reliability: a lock file prevents concurrent runs; today's edition is never
regenerated twice (saved markdown is reused without new LLM calls after a
failed push); insufficient news yields an explicit skip instead of invented
content; the final console line always conforms to the AgentOps text-output
contract (`AGENT_CONTRACT.md`).

## Sources (32)

The registry lives in `collector.py::SOURCES` (name, category, URL, method).
`reports/source_coverage.md` is rewritten every run with per-source fetch/keep
stats and failure reasons — 31/32 integrations verified live; OpenReview's
notes API is bot-gated from this network (HTTP 403/400) and recorded as such.

- **AI labs (9):** OpenAI, Anthropic, Google DeepMind, Meta (Engineering AI feed —
  ai.meta.com is JS-only), Mistral, DeepSeek, Qwen (via Hugging Face model API —
  qwen.ai is JS-only), Microsoft Research, NVIDIA.
- **Podcasts (5):** Dwarkesh, Latent Space, Cognitive Revolution, Google DeepMind
  Podcast (episode pages incl. transcripts), Last Week in AI. RSS show notes only —
  no audio transcription.
- **Academic (6):** arXiv cs.AI, arXiv cs.LG, HF Daily Papers, OpenReview
  (degraded, see above), METR, Epoch AI.
- **Independent analysis (6):** Simon Willison, Lilian Weng, Interconnects,
  Ahead of AI, Import AI, The Batch.
- **Industry & community (6):** Hacker News (front page, AI-filtered), GitHub
  (Search API for trending AI repos — the web page is JS-rendered for bots),
  TechCrunch AI, MIT Technology Review (AI-filtered), Ars Technica (AI-filtered),
  Reddit LocalLLaMA (via the Arctic Shift open API — Reddit blocks plain clients).

Method notes: RSS/Atom and official JSON APIs are preferred. A few sites need
lightweight HTML extraction of listing links plus article bodies (Anthropic,
Mistral, Batch, DeepMind podcast, Qwen-fallback). Qwen releases are tracked
through Hugging Face; GitHub trending through the official Search API.

## Images (licensed figures for new editions)

New editions may carry 1–3 genuinely relevant figures — a useful diagram or a
concrete subject beats stock filler. Rules enforced in code (`images.py`):

- Only public-domain / open-licensed assets or explicit reuse permission.
  Original-site Open Graph or feed images are candidates, never permission.
- No hotlinks: validated raster files (PNG/JPEG/GIF/WebP, magic-byte checked,
  ≤2 MB, 20 s timeout) are downloaded to Pages-relative `docs/assets/` paths.
- No arbitrary URL fetch from model output: the model must not emit images
  (`editor.SYSTEM`, prompt rule); `images.policy_filter()` strips any remote
  image markdown to its alt text (text-only fallback). Only local
  `assets/...` figures render, with `onerror` text fallback in the page.
- Every figure keeps exact source-page, creator, and license links plus a
  caption and concise alt text, and names the story it belongs to.
- Relevance is judged from grounded metadata (source page, license record) —
  no vision model or extra service runs in this pipeline. The live-edition
  registry is `content/images.json` (optional; absent/empty = automatic path
  alone, text-only if nothing eligible); entries require
  source/creator/license/caption/alt/story fields.
- Bounded automatic discovery for normal future editions (`images.py`):
  concrete queries grounded in verified retained stories (concept rules +
  capitalized phrases; generic/ambiguous skipped) → Wikimedia Commons Action
  API `imageinfo` + reuse metadata (`extmetadata`: description/artist/license;
  see https://www.mediawiki.org/wiki/API:Imageinfo/en). Exact safe hosts
  (`commons.wikimedia.org` API, `commons`/`upload.wikimedia.org` downloads,
  https only, unsafe redirects rejected), allow-listed reusable licenses only
  (CC0/CC BY/CC BY-SA versioned, public domain; NC/ND/copyrighted/GPL/GFDL/
  missing rejected, no guessing), raster/size gates (existing ≤2 MB/20 s/
  magic-byte limits), token-overlap relevance, hedged captions (illustrative,
  never the specific reported event). Text-only fallback on any shortfall.

## Editorial structure (v2)

Editions now open with **What changed** (dated, cited) and **How the stories
connect** (each link citing both sides), use theme sections with concrete
examples and at least one source-backed comparison each (where sources agree,
disagree, or measure different things), and close with **What remains
uncertain / worth watching** (each item naming the missing evidence). Generic
per-section "Why it matters" boilerplate, hype adjectives without cited
measurements, and repetition are out; significance must name the practitioner
decision it changes. Citation, date, and verbatim-overlap verification are
unchanged. `docs/preview/` shows old-vs-new framing on identical facts.

## Preview fixtures

`python3 tools/build_preview.py` rebuilds `docs/preview/` (served by Pages,
excluded from homepage, archive, and Atom feed): a marked test edition with
manual licensed figures plus at least one live automatically discovered figure
via the same no-registry Commons path used for fresh editions, with an
old-vs-new framing comparison on identical public facts. It never touches
`content/posts/`, historical `docs/` pages, or `state/`. Regressions:
`python3 -m unittest discover -s tests` (48 tests).

## GitHub Pages setup

The site is prebuilt static HTML in `docs/`, so Pages serves it directly with
no build step and no Actions workflows:

1. Push this repo to GitHub.
2. Set Pages **Source → Deploy from a branch → `master` / `docs`**.
3. Set `site.base_url` in `config.json` to the Pages URL so editions link to
   their public address.

Scheduling lives outside this repo: point your agent system at the command
`python main.py generate-post` (daily). There is no cron, timer, or scheduled
workflow in here — see [AGENT_CONTRACT.md](AGENT_CONTRACT.md).

## Files

- `main.py` — the single CLI command and pipeline orchestration.
- `collector.py` — registry, HTTP, feeds, collectors, normalization, dedup.
- `editor.py` — Meta API client, generation, verification.
- `store.py` — `.env` loading, JSON state, locks, slugs, reading time.
- `website.py` — Markdown→HTML, site pages, Atom feed, figure/preview CSS.
- `images.py` — licensed-figure policy, raster validation, attribution.
- `tools/build_preview.py` — rebuilds `docs/preview/` fixtures only.
- `publisher.py` — git commit/push with push-confirmed semantics.
- `config.json` — site, collection window, LLM model/budgets, paths.
- `content/posts/` — Markdown editions (committed). `docs/` — generated site
  (committed). `state/` — JSON memory (committed). `.cache/` — HTTP cache
  (ignored). `reports/source_coverage.md` — per-run source report.

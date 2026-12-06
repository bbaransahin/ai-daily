# Agent contract — `python main.py generate-post`

This is the machine interface your scheduler (AgentOps or any other agent
system) drives. Plain stdio, no server, no callbacks.

## Invocation

```
python main.py generate-post [--force]
```

- `--force`: regenerate even if today's edition already exists. Without it the
  run is idempotent — an existing edition for today is reused, never rebuilt.
- Needs `config.json` in the working directory and the LLM key in `.env`
  (`META_API_KEY`, falling back to `META_API` / `META_API_TOKEN`). Without a
  key the run still works in digest mode (no new synthesis).
- Single-instance: a lock file (`.aidaily.lock`) aborts concurrent runs.

## Output protocol

- `stdout`: human-readable progress logs (`Step 1/8` … `Step 8/8`).
- The **last line on stdout** is always the machine result:

```
@@AGENT_RESULT {"success": true, "model": "...", "tokens_input": 0, "tokens_output": 0, "message": "..."}
```

- On a published edition the payload also carries
  `"result": {"type": "text", "text": "<title>\nURL: <edition url>\n<summary>"}`.
- Exit code `0` = published or already-current (nothing to do).
  Exit code `1` = failure (generation failed, no verifiable citations, push
  failed, lock held, or crash). A failed push never marks items seen — the next
  run reuses the saved Markdown without new LLM calls.

## Result cases

| Situation | `success` | exit |
|---|---|---|
| Published new edition | `true` | 0 |
| Today's edition already recorded, or insufficient fresh items (`<3`) | `true` | 0 |
| Lock held / generation empty / zero citations / push failed / crash | `false` | 1 |

## Scheduler notes

- There is deliberately **no schedule in this repo**: no cron, no timer, no
  scheduled workflow. Schedulers just run the command above (e.g. daily) and
  parse the final `@@AGENT_RESULT` line for status, token usage, and the
  published URL.
- Each successful run commits and pushes (`content/posts/`, `docs/`,
  `reports/source_coverage.md`, `state/`) over the repo's SSH remote, so the
  branch-served Pages site updates itself.

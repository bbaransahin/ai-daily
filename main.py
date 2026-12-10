"""AI Daily — autonomous daily AI editorial agent.

Single production command:
    python main.py generate-post
"""
import argparse
import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone

import collector
import editor
import images
import publisher
import store
import website


def log(msg):
    print(msg, flush=True)


def result_line(payload):
    print("@@AGENT_RESULT " + json.dumps(payload, ensure_ascii=False))


def coverage_report(report, since_iso=None, path="reports/source_coverage.md"):
    ok = [k for k, v in report.items()
          if not k.startswith("_") and v.get("status") == "ok"]
    failed = [(k, v) for k, v in report.items()
              if not k.startswith("_") and v.get("status") != "ok"]
    tot = report.get("_totals", {})
    lines = ["# Source coverage report", "",
             "Generated: %s" % datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "Collection window: items dated since %s (undated listing items kept)"
             % (since_iso[:10] if since_iso else "beginning"),
             "Items collected: %s (raw) -> %s (deduped)"
             % (tot.get("raw"), tot.get("deduped")), "",
             "## Working sources (%d)" % len(ok), ""]
    for k in sorted(ok):
        v = report[k]
        spec = next(s for s in collector.SOURCES if s["name"] == k)
        lines.append("- **%s** [%s, %s]: %d fetched, %d kept, avg %d chars, "
                     "%d%% with dates"
                     % (k, spec["category"], spec["method"], v["items"],
                        v["kept"], v["avg_chars"], v["with_dates_pct"]))
    lines += ["", "## Unavailable sources (%d)" % len(failed), ""]
    for k, v in failed:
        spec = next(s for s in collector.SOURCES if s["name"] == k)
        lines.append("- **%s** [%s, %s]: FAILED — %s. Notes: %s"
                     % (k, spec["category"], spec["method"],
                        v.get("error"), spec.get("notes", "n/a")))
        lines.append("  Endpoint(s): %s"
                     % (", ".join(spec.get("feeds", [])) or spec.get("url", "?")))
    lines += ["",
              "## Extraction quality",
              "Quality gate: kept items carry substantive text (min length), "
              "boilerplate/cookie pages are rejected, and keyword filters apply "
              "to general-interest feeds. Deduplication is by canonical URL id "
              "then content hash.",
              "",
              "## Source registry",
              "The authoritative registry lives in `collector.py::SOURCES` "
              "(name, category, URL, collection method per source)."]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def generate_post(args):
    with open("config.json", encoding="utf-8") as f:
        config = json.load(f)
    store.load_dotenv()
    store.ensure_dirs(config)
    state = store.load_state(config)
    model = config["llm"]["model"]
    today = store.today_str()

    lock = store.Lock()
    if not lock.acquire():
        msg = "another generate-post run is already active; aborting"
        log(msg)
        result_line({"success": False, "model": model, "tokens_input": 0,
                     "tokens_output": 0, "message": msg})
        return 1
    try:
        posts_dir = config["publishing"]["posts_dir"]
        # Duplicate prevention: today's edition already recorded?
        if any(e.get("date") == today for e in state["editions"]) and not args.force:
            msg = "edition for %s already published; skipping" % today
            log(msg)
            result_line({"success": True, "model": model, "tokens_input": 0,
                         "tokens_output": 0, "message": msg})
            return 0

        # Recovery: today's markdown exists locally but was never published?
        existing = sorted(f for f in os.listdir(posts_dir)
                          if f.startswith(today) and f.endswith(".md")) \
            if os.path.isdir(posts_dir) else []
        recovered_md, recovered_path = None, None
        if existing and not args.force:
            recovered_path = os.path.join(posts_dir, existing[-1])
            with open(recovered_path, encoding="utf-8") as f:
                recovered_md = f.read()
            log("Step 0/8: found unpublished local edition %s; reusing "
                "(no new LLM calls)" % recovered_path)

        if recovered_md is None:
            # 1. Collection window: first run -> window_days; else since last
            #    success minus overlap.
            last_ok = state["collection"].get("last_success")
            if last_ok:
                since = (datetime.fromisoformat(last_ok) -
                         timedelta(hours=config["collection"].get("overlap_hours", 6)))
                since_iso = since.isoformat()
            else:
                since_iso = (datetime.now(timezone.utc) -
                             timedelta(days=config["collection"].get("window_days", 7))
                             ).isoformat()
            log("Step 1/8: collecting from %d sources (since %s)..."
                % (len(collector.SOURCES), since_iso[:10]))
            items, report = collector.collect_all(config, since_iso)
            ok_n = sum(1 for k, v in report.items()
                       if not k.startswith("_") and v.get("status") == "ok")
            log("Step 2/8: collected %d items (%d raw) from %d/%d sources"
                % (report["_totals"]["deduped"], report["_totals"]["raw"],
                   ok_n, len(collector.SOURCES)))
            cov = coverage_report(report, since_iso)
            log("  coverage report: %s" % cov)

            # 3. Freshness filter: skip already-processed ids/hashes.
            fresh = [it for it in items if it["id"] not in state["seen"]]
            log("Step 3/8: %d fresh items after dedup against %d seen"
                % (len(fresh), len(state["seen"])))
            if len(fresh) < 3:
                msg = ("insufficient new information (%d fresh items); "
                       "skipping edition" % len(fresh))
                log(msg)
                state["collection"]["last_attempt"] = collector.utcnow_iso()
                store.save_state(config, state)
                result_line({"success": True, "model": model, "tokens_input": 0,
                             "tokens_output": 0, "message": msg})
                return 0

            # 4-5. Editorial generation.
            client = editor.MetaClient(config["llm"]["base_url"], model,
                                       store.get_api_key())
            log("Step 4/8: generating edition with %s%s..."
                % (model, "" if client.available else " (key missing -> digest mode)"))
            try:
                markdown, urlmap, used_llm, evidence = editor.generate_edition(
                    client, today, fresh, config)
            except Exception as e:  # noqa: BLE001
                log("  generation failed: %s" % repr(e)[:200])
                markdown, urlmap, used_llm, evidence = None, None, False, ""
            if not markdown:
                msg = "edition generation produced nothing; aborting"
                log(msg)
                result_line({"success": False, "model": model,
                             "tokens_input": client.tokens_input if 'client' in locals() else 0,
                             "tokens_output": 0, "message": msg})
                return 1

            # 6. Verification.
            log("Step 5/8: verifying citations, dates and overlap...")
            vrep = editor.verify_edition(markdown, urlmap or {}, fresh)
            if vrep["issues"]:
                log("  issues: %s" % "; ".join(vrep["issues"][:5]))
                markdown = editor.apply_verification(markdown, vrep)
            # Image policy: the model must not emit images; strip any remote
            # image markdown to its alt text (text-only fallback). Only local
            # pipeline-verified assets/... figures are ever rendered.
            markdown = images.policy_filter(markdown)
            if used_llm and not vrep["issues"]:
                verdict = editor.llm_verify(client, markdown, evidence)
                log("  editorial review: %s" % verdict[:200].replace("\n", " "))
                if verdict.strip().upper() != "OK" and "unavailable" not in verdict:
                    log("  advisory issues noted; keeping verified draft")
            log("  citations valid: %d" % vrep["citations"])
            if vrep["citations"] == 0 and used_llm:
                msg = "no verifiable citations; refusing to publish"
                log(msg)
                result_line({"success": False, "model": model,
                             "tokens_input": client.tokens_input,
                             "tokens_output": client.tokens_output,
                             "message": msg})
                return 1

            # Licensed figures (optional manual registry + bounded automatic
            # Commons discovery). Text-only fallback on any shortfall.
            try:
                _stories = [{"title": it.get("title", ""),
                             "url": it.get("url", ""),
                             "content": it.get("content", "")}
                            for it in fresh
                            if it.get("title") and it.get("url")]
                _manual = [e for e in images.load_registry()
                           if e.get("story_url") and e["story_url"] in markdown]
                _slots = max(0, 3 - len(_manual[:3]))
                _auto = images.discover_figures(_stories,
                                                max_figures=min(_slots, 2)) \
                    if _slots else []
                _entries = (_manual[:3] + _auto)[:3]
                if _entries:
                    _assets = os.path.join(config["publishing"]["site_dir"],
                                           "assets")
                    _saved = images.download_figures(_entries, _assets,
                                                     date_prefix=today)
                    markdown = images.attach_figures_to_markdown(markdown,
                                                                _saved)
                    log("  figures: %d attached (%d manual, %d auto)"
                        % (len(_saved), len(_manual[:3]), len(_auto)))
                else:
                    log("  figures: none eligible (text-only edition)")
            except Exception as exc:  # noqa: BLE001 - text-only fallback
                log("  figures unavailable, continuing text-only: %r" % (exc,))

            # Title + save.
            import re as _re
            title = "AI Daily — %s" % today
            m = _re.search(r"^#\s+(.+)$", markdown, _re.M)
            if m:
                title = m.group(1).strip()[:120]
            # Drop near-duplicate paragraphs (model repetition safety net).
            markdown = _dedup_paragraphs(markdown)
            minutes = store.estimate_reading_minutes(markdown)
            body = markdown if markdown.startswith("---") else (
                editor.frontmatter(title, today, minutes, vrep["citations"]) + markdown)
            slug = store.slugify(title)[:40].replace(today, "").strip("-")
            fname = "%s-%s.md" % (today, slug or "edition")
            md_path = os.path.join(posts_dir, fname)
            with open(md_path, "w", encoding="utf-8") as f:
                f.write(body)
            log("Step 6/8: saved %s (%d min read)" % (md_path, minutes))
        else:
            markdown = recovered_md
            md_path = recovered_path
            client = editor.MetaClient(config["llm"]["base_url"], model,
                                       store.get_api_key())
            used_llm = False
            title = "AI Daily — %s" % today

        # 7. Website.
        log("Step 7/8: rebuilding static site...")
        site_info = website.build_site(config, model)
        log("  site: %d pages, latest=%s" % (site_info["pages"], site_info["latest"]))

        # 8. Publish via git.
        log("Step 8/8: publishing via git...")
        pub = publisher.publish(
            [md_path, config["publishing"]["site_dir"], "reports/source_coverage.md",
             config["publishing"]["state_dir"]],
            "Daily AI edition %s" % today)
        log("  " + pub["detail"])
        if pub["detail"] == "no changes to commit":
            msg = "edition %s already committed; nothing new to publish" % today
            log(msg)
            result_line({"success": True, "model": model,
                         "tokens_input": client.tokens_input,
                         "tokens_output": client.tokens_output,
                         "message": msg})
            return 0
        url = publisher.public_url(config)

        if pub["confirmed"]:
            state["collection"]["last_success"] = collector.utcnow_iso()
            for it in (fresh if recovered_md is None else []):
                state["seen"][it["id"]] = {
                    "source": it["source"], "title": it["title"],
                    "url": it["url"], "published": it["published"],
                    "hash": it["hash"]}
            state["topics"].append({"date": today, "title": title})
            state["editions"].append({"date": today, "title": title,
                                      "file": md_path, "commit": pub["commit"],
                                      "url": ((url + "posts/%s.html"
                                               % os.path.basename(md_path)[:-3])
                                              if url else "")})
            store.save_state(config, state)
            msg = "published %s (%s)" % (title, pub["commit"])
            log("Done: " + msg)
            result_line({
                "success": True, "model": model,
                "tokens_input": client.tokens_input,
                "tokens_output": client.tokens_output,
                "message": msg + (" | " + url if url else ""),
                "result": {"type": "text",
                           "text": "%s\n%s\n%s" % (
                               msg,
                               ("URL: " + url) if url else "URL: pending Pages deployment",
                               markdown_summary(markdown))}})
            return 0
        # Not confirmed: keep everything local for recovery.
        if recovered_md is None:
            # Do NOT mark items seen; next run reuses the saved markdown.
            state["collection"]["last_attempt"] = collector.utcnow_iso()
            store.save_state(config, state)
        msg = "edition saved locally (%s) but NOT publicly confirmed: %s" \
              % (md_path, pub["detail"])
        log(msg)
        result_line({"success": False, "model": model,
                     "tokens_input": client.tokens_input,
                     "tokens_output": client.tokens_output,
                     "message": msg,
                     "result": {"type": "text", "text": msg}})
        return 1
    except Exception:  # noqa: BLE001 - top-level guard with traceback in logs
        tb = traceback.format_exc(limit=8)
        log("FATAL:\n" + tb)
        result_line({"success": False, "model": config["llm"]["model"],
                     "tokens_input": 0, "tokens_output": 0,
                     "message": "generate-post crashed: " +
                                tb.strip().splitlines()[-1][:200]})
        return 1
    finally:
        lock.release()


def _dedup_paragraphs(markdown):
    import re as _re
    parts = _re.split(r"(\n\s*\n)", markdown)
    seen, out = set(), []
    for p in parts:
        if not p.strip() or _re.fullmatch(r"\s*", p):
            out.append(p)
            continue
        key = _re.sub(r"\s+", " ", p.strip().lower())
        if len(key) > 200 and key in seen:
            continue
        seen.add(key)
        out.append(p)
    return "".join(out)


def markdown_summary(markdown):
    lines = [l.strip("# *") for l in markdown.split("\n")
             if l.strip().startswith(("## ", "- ", "* "))][:6]
    return " | ".join(l[:120] for l in lines)[:500]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="main.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate-post", help="run the full daily pipeline")
    g.add_argument("--force", action="store_true",
                   help="regenerate even if today's edition exists")
    ns = ap.parse_args(argv)
    if ns.cmd == "generate-post":
        return generate_post(ns)
    return 2


if __name__ == "__main__":
    sys.exit(main())

"""Publishing: git commit + push. Only marks published after push succeeds."""
import os
import subprocess


def _run(args, timeout=120):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()[-2000:]
    except Exception as e:  # noqa: BLE001
        return 99, repr(e)[:300]


def in_repo():
    return _run(["git", "rev-parse", "--git-dir"])[0] == 0


def remote_url():
    code, out = _run(["git", "remote", "get-url", "origin"])
    return out.split("\n")[0].strip() if code == 0 and out else ""


def public_url(config):
    base = (config.get("site", {}).get("base_url") or "").strip()
    if base:
        return base
    remote = remote_url()
    # github.com:USER/REPO(.git) -> https://USER.github.io/REPO/
    import re
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", remote)
    if m:
        return "https://%s.github.io/%s/" % (m.group(1), m.group(2))
    return ""


def publish(files, message):
    """Stage, commit and push. Returns dict with pushed/confirmed state."""
    if not in_repo():
        return {"pushed": False, "confirmed": False, "commit": "",
                "detail": "not a git repository; article saved locally only"}
    existing = [f for f in files if os.path.exists(f)]
    if not existing:
        return {"pushed": False, "confirmed": False, "commit": "",
                "detail": "nothing to publish"}
    code, out = _run(["git", "add", "--"] + existing)
    if code != 0:
        return {"pushed": False, "confirmed": False, "commit": "",
                "detail": "git add failed: " + out[-300:]}
    code, out = _run(["git", "diff", "--cached", "--quiet"])
    if code == 0:
        return {"pushed": False, "confirmed": False, "commit": "",
                "detail": "no changes to commit"}
    code, out = _run(["git", "commit", "-m", message])
    if code != 0:
        return {"pushed": False, "confirmed": False, "commit": "",
                "detail": "git commit failed: " + out[-300:]}
    _, sha = _run(["git", "rev-parse", "--short", "HEAD"])
    if not remote_url():
        return {"pushed": False, "confirmed": False, "commit": sha,
                "detail": "committed %s locally; no remote configured" % sha}
    code, out = _run(["git", "push", "-u", "origin", "HEAD"], timeout=180)
    if code != 0:
        return {"pushed": False, "confirmed": False, "commit": sha,
                "detail": "push failed (saved locally as %s): %s"
                          % (sha, out[-300:])}
    return {"pushed": True, "confirmed": True, "commit": sha,
            "detail": "committed %s and pushed" % sha}

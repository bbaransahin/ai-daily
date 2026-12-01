"""Lightweight local persistence: JSON state + Markdown editions, file locking."""
import json
import os
import re


def load_dotenv(path=".env"):
    """Minimal .env loader (KEY=value, ignores comments). No dependency."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip("'\"")
            if k and k not in os.environ:
                os.environ[k] = v


def get_api_key():
    return (os.environ.get("META_API_KEY")
            or os.environ.get("META_API")
            or os.environ.get("META_API_TOKEN") or "").strip()


def ensure_dirs(config):
    pub = config["publishing"]
    for key in ("posts_dir", "state_dir", "cache_dir"):
        os.makedirs(pub.get(key, key), exist_ok=True)
    os.makedirs("reports", exist_ok=True)


def _path(state_dir, name):
    return os.path.join(state_dir, name)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_state(config):
    sd = config["publishing"].get("state_dir", "state")
    return {
        "collection": load_json(_path(sd, "collection.json"), {}),
        "seen": load_json(_path(sd, "seen.json"), {}),
        "topics": load_json(_path(sd, "topics.json"), []),
        "editions": load_json(_path(sd, "editions.json"), []),
    }


def save_state(config, state):
    sd = config["publishing"].get("state_dir", "state")
    os.makedirs(sd, exist_ok=True)
    save_json(_path(sd, "collection.json"), state["collection"])
    save_json(_path(sd, "seen.json"), state["seen"])
    save_json(_path(sd, "topics.json"), state["topics"])
    save_json(_path(sd, "editions.json"), state["editions"])


class Lock:
    """Single-instance guard via a lock file."""

    def __init__(self, path=".aidaily.lock"):
        self.path = path
        self.held = False

    def acquire(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    pid = f.read().strip()
                if pid and _pid_alive(int(pid)):
                    return False
            except (OSError, ValueError):
                pass
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        self.held = True
        return True

    def release(self):
        if self.held:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.held = False


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, OverflowError):
        return False


def today_str():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def slugify(title, max_len=60):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return (s[:max_len] or "edition").strip("-")


def estimate_reading_minutes(markdown):
    words = len(re.findall(r"[A-Za-z0-9']+", markdown))
    return max(1, round(words / 200))

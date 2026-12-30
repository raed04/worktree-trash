"""A made-up release on a small web server of our own, and the install scripts run against it, for tests and smoke.py."""

import functools
import http.server
import os
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit

from practice import ENV

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class Site:
    """Serves a folder on 127.0.0.1 until close()."""

    def __init__(self, folder):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def answers(address):
    """Whether this computer reaches its own server now."""
    at = urlsplit(address)
    try:
        socket.create_connection((at.hostname, at.port), timeout=1).close()
    except OSError:
        return False
    return True


def run_ps1(shell, env, *, uninstall=False, before=""):
    """As people run it: fetched and given to the shell as text, on a computer where script files are not allowed.

    Now and then Windows drops all connections to itself for some seconds. So another thread keeps looking whether the
    server can be reached. Only if it could not, a run that failed is done again, twice at most."""
    get = f"(irm {env['SITE']}/install.ps1)"
    line = f"& ([scriptblock]::Create({get})) -Uninstall" if uninstall else f"{get} | iex"
    command = [shell, "-NoProfile", "-ExecutionPolicy", "Restricted", "-Command", before + line]
    for left in (2, 1, 0):
        silent, over = threading.Event(), threading.Event()

        def look(silent=silent, over=over):
            while True:
                if not answers(env["SITE"]):
                    silent.set()
                if over.wait(0.3):
                    return

        watch = threading.Thread(target=look, daemon=True)
        watch.start()
        try:
            done = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        finally:
            over.set()
            watch.join()
        if not done.returncode or not silent.is_set() or not left:
            return done
        for _ in range(60):
            if answers(env["SITE"]):
                break
            time.sleep(0.5)


def run_sh(env, *words):
    script = f'curl -fsSL "{env["SITE"]}/install.sh" | sh -s -- "$@"'
    return subprocess.run(["sh", "-c", script, "sh", *words], env=env, capture_output=True, text=True, timeout=120)


def clean_env(site, home, path):
    """An environment in which the scripts cannot reach the real settings of whoever runs this."""
    env = {k: v for k, v in ENV.items() if not k.upper().startswith(("WORKTREE_TRASH", "XDG_", "ZDOTDIR"))}
    return {
        **env,
        "SITE": site.address,
        "WORKTREE_TRASH_DOWNLOAD": site.address,
        "HOME": home,
        "LOCALAPPDATA": os.path.join(home, "local data"),
        "PATH": path,
    }

# -*- coding: utf-8 -*-
"""What happens on its own when Revit opens: update the extension from git and
start the network MCP server, so nobody has to click Atualizar or Iniciar.

Runs from startup.py on a background thread (see run_in_background), so a slow
or offline git fetch never holds up Revit. Pure helpers at the top are unit
tested under CPython and checked under IronPython 2.7 in CI; pyRevit and .NET
imports stay inside the functions that need them.

Settings live in %LOCALAPPDATA%\\RevitMCPPython\\settings.json:
    auto_update        true (default) / false
    auto_start_remote  true / false / missing = start only when a remote token
                       already exists, i.e. someone set up remote access on
                       this PC once. A fresh install never opens a network
                       port on its own.
"""
import json
import os
import time

SETTINGS_FILE = "settings.json"
LOCK_FILE = "autostart.lock"
# Two Revit sessions opening together must not both run git or start servers.
LOCK_SECONDS = 120


def state_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "RevitMCPPython")


def settings_path():
    return os.path.join(state_dir(), SETTINGS_FILE)


def lock_path():
    return os.path.join(state_dir(), LOCK_FILE)


def read_settings(path=None):
    try:
        with open(path or settings_path()) as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (IOError, OSError, ValueError):
        return {}


def write_setting(key, value, path=None):
    path = path or settings_path()
    data = read_settings(path)
    data[key] = value
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    with open(path, "w") as stream:
        json.dump(data, stream, indent=2, sort_keys=True)


def auto_update_enabled(settings):
    return settings.get("auto_update", True) is not False


def auto_start_enabled(settings, has_token):
    """True/False when set explicitly; otherwise follow whether remote access
    was ever set up on this PC (a remote token exists)."""
    value = settings.get("auto_start_remote")
    if value is None:
        return bool(has_token)
    return value is True


def lock_is_fresh(path=None, now=None, seconds=LOCK_SECONDS):
    """True when another Revit session took the startup lock moments ago."""
    path = path or lock_path()
    now = time.time() if now is None else now
    try:
        return now - os.path.getmtime(path) < seconds
    except (IOError, OSError):
        return False


def take_lock(path=None):
    path = path or lock_path()
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    with open(path, "w") as stream:
        stream.write(time.strftime("%Y-%m-%d %H:%M:%S"))


def server_action(running, stale, wanted):
    """What to do with the network server: "start", "restart" or "none"."""
    if running:
        return "restart" if stale else "none"
    return "start" if wanted else "none"


# ---- pyRevit / .NET below (IronPython inside Revit) ----

def update_extension(root, logger):
    """Fast-forward this git checkout like the Atualizar button.

    Returns (old_sha, new_sha); equal when nothing changed. Errors are logged
    and the current version keeps running.
    """
    from pyrevit.coreutils import git as libgit
    from pyrevit.versionmgr import updater
    repo_path = libgit.libgit.Repository.Discover(root)
    if not repo_path:
        logger.info("Auto-update skipped: the extension is not a git checkout")
        return None, None
    repo_info = libgit.get_repo(repo_path)
    old_sha = repo_info.last_commit_hash
    if not updater.has_pending_updates(repo_info):
        return old_sha, old_sha
    new_sha = updater.update_repo(repo_info).last_commit_hash
    logger.info("Revit MCP auto-updated from %s to %s", old_sha[:7], (new_sha or "")[:7])
    return old_sha, new_sha


def notify(message):
    try:
        from pyrevit import forms
        forms.toast(message, title="Revit MCP")
    except Exception:
        pass


def ensure_server(logger, wanted):
    """Start the network server, or restart it when it runs older code."""
    from . import remote_server as server
    from .self_update import installed_commit, server_is_stale
    running = server.is_running()
    stale = running and server_is_stale(server.read_state(),
                                        installed_commit(server.extension_root()))
    action = server_action(running, stale, wanted)
    if action == "none":
        return action
    if not server.find_uv():
        logger.warning("Remote server not started automatically: uv is not installed "
                       "(use MCP > Remote > Iniciar servidor once)")
        return "no-uv"
    port = (server.read_state() or {}).get("port", server.DEFAULT_PORT)
    if action == "restart":
        server.stop()
    # wait_sec=0: launch and return; the server finishes starting on its own.
    server.start(port, wait_sec=0)
    logger.info("Remote server %s automatically on port %s",
                "restarted" if action == "restart" else "started", port)
    return action


def run(root, logger):
    """Auto-update, then make sure the network server is up if it should be."""
    if lock_is_fresh():
        logger.info("Revit MCP startup tasks skipped: another Revit session ran them")
        return
    take_lock()
    settings = read_settings()
    if auto_update_enabled(settings):
        try:
            old_sha, new_sha = update_extension(root, logger)
            if old_sha and new_sha and old_sha != new_sha:
                notify(u"Revit MCP atualizado ({} \u2192 {}). Ferramentas novas no "
                       u"Revit valem a partir da próxima abertura.".format(old_sha[:7],
                                                                          new_sha[:7]))
        except Exception as error:
            logger.warning("Revit MCP auto-update failed, keeping this version: %s", error)
    try:
        from .pairing import is_paired
        from .remote_token import has_remote_token
        wanted = auto_start_enabled(settings, has_remote_token()) and is_paired()
        ensure_server(logger, wanted)
    except Exception as error:
        logger.warning("Revit MCP remote server auto-start failed: %s", error)


def run_in_background(root, logger):
    """Run the startup tasks on a background thread so Revit opens at once."""
    from System.Threading import Thread, ThreadStart

    def work():
        try:
            run(root, logger)
        except Exception as error:
            logger.error("Revit MCP startup tasks failed: %s", error)

    thread = Thread(ThreadStart(work))
    thread.IsBackground = True
    thread.Start()
    return thread

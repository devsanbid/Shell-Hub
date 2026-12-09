"""Where shell-hub keeps things. Everything lives under ~/.config/shell-hub
(the user's rule: nothing outside ~/.config is changed by the switcher)."""
from pathlib import Path
import os


def _home() -> Path:
    h = os.environ.get("HOME", "")
    if os.path.isabs(h):
        return Path(h)
    import pwd                          # HOME unset, empty or relative
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _xdg(var: str, default: Path) -> Path:
    """An XDG base directory. Per the spec an empty or relative value is
    ignored: XDG_CONFIG_HOME="" must not make the current folder ~/.config."""
    v = os.environ.get(var, "")
    return Path(v) if os.path.isabs(v) else default


HOME = _home()
CONFIG = _xdg("XDG_CONFIG_HOME", HOME / ".config")
ROOT = CONFIG / "shell-hub"          # shell-hub's own state
STORE = ROOT / "profiles"            # staged profiles: STORE/<id>/config/<path>
BASE = ROOT / "base"                 # what was in ~/.config before a profile took a path
STATE = ROOT / "state.json"          # active profile, owned paths, running daemons
SETTINGS = ROOT / "settings.toml"    # user overrides from the settings center
COMMON = ROOT / "common"             # common Hyprland layer every profile loads
LOG = ROOT / "switch.log"
LOGS = ROOT / "logs"                 # output of each profile's start commands: LOGS/<id>.log

PROJECT = Path(__file__).resolve().parent.parent
RECIPES = PROJECT / "recipes"
UPSTREAM = PROJECT / "upstream"      # dev clones; installs use CACHE
CACHE = _xdg("XDG_CACHE_HOME", HOME / ".cache") / "shell-hub" / "src"

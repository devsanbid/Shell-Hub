"""Settings adapters, one module per config format. Each has

    read(recipe, spec) -> list[Feature]    spec is the recipe's [[settings]] entry
                                            (with "path" resolved by the registry)
    write(feature, value) -> str            applies one value, returns a message

and raises ValueError with a readable message when it refuses a write.

A feature of kind "list" holds a Python list of scalars (str, int, float,
bool) as its value; write() then takes the whole new list.
"""
import os
import re
import stat
import tempfile
from pathlib import Path

COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|rgba?\([0-9a-fA-F, .]+\)|0x[0-9a-fA-F]{6,8})$")


def humanize(key: str) -> str:
    k = str(key)
    unit = ""
    for suf, u in (("_ms", "ms"), ("_px", "px"), ("_sec", "s"), ("_s", "s"), ("_pct", "%")):
        if k.endswith(suf) and len(k) > len(suf):
            k, unit = k[: -len(suf)], u
            break
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k).replace("_", " ").replace("-", " ").strip()
    words = words[:1].upper() + words[1:]
    return f"{words} ({unit})" if unit else words


def kind_of(v) -> str:
    if isinstance(v, bool):
        return "toggle"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str) and COLOR_RE.match(v.strip()):
        return "color"
    if isinstance(v, (list, dict)):
        return "list"
    return "value"


def is_scalar(v) -> bool:
    return isinstance(v, (str, int, float, bool))


def scalar_list(v) -> bool:
    """A list the settings center can edit item by item."""
    return isinstance(v, list) and all(is_scalar(x) for x in v)


def check_list(value) -> list:
    if not scalar_list(value):
        raise ValueError("a list of plain values (text, numbers, true/false) only")
    return list(value)


def decimals(v: float, most: int = 6) -> int:
    """The decimals a float needs to be shown as it is: 0.875 -> 3, and
    0.30000001192092896 (a 32-bit float Noctalia exports) -> 1. A value
    that needs more than `most` gets `most`."""
    for d in range(most + 1):
        if abs(round(v, d) - v) <= 1e-7 * max(1.0, abs(v)):
            return d
    return most


def number_bounds(v) -> dict:
    """Generous SpinRow bounds for a number with no declared range. A float
    shows at least the decimals it has, so the row never displays (and on
    losing focus re-reads) a rounded value."""
    if isinstance(v, float):
        return {"min": -100000.0, "max": 100000.0, "step": 0.05, "digits": max(2, decimals(v))}
    return {"min": -1000000, "max": 1000000, "step": 1, "digits": 0}


def same(a, b) -> bool:
    """Deep equality that tells strings, numbers and booleans apart, but lets
    1 and 1.0 match (Lua and JSON don't keep that difference)."""
    def num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)
    if num(a) and num(b):
        return a == b or abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def _umask() -> int:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("Umask:"):
                return int(line.split()[1], 8)
    except OSError:
        pass
    return 0o022


def read_text(path) -> str:
    """A file's text exactly as stored (no newline translation)."""
    return Path(path).read_bytes().decode("utf-8")


def atomic_write(path, text: str, check=None) -> Path:
    """Replace the file at `path` (following symlinks, so a link into the
    profile store stays a link) with `text`: written to a temp file in the
    same directory, fsynced, given the old file's mode, checked with
    `check(temp_path)` if given (it raises to abort), then renamed over the
    old one. A crash leaves either the old file or the new one, never half.
    The temp name doesn't end in the file's extension, so directory
    watchers that filter on it (KoolDots' LuaConfigWatch: *.lua) see only
    the final rename."""
    real = Path(os.path.realpath(path))
    try:
        mode = stat.S_IMODE(real.stat().st_mode)
    except FileNotFoundError:
        mode = 0o666 & ~_umask()
    fd, tmp = tempfile.mkstemp(prefix=f".{real.name}.", suffix=".shellhub-tmp", dir=real.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        if check:
            check(Path(tmp))
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    try:
        dfd = os.open(real.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return real

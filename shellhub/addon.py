"""Add-ons: attach a group = "addon" recipe to a profile.

    shell-hub addon enable <addon> [--profile <id>]   (default: active profile)
    shell-hub addon disable <addon> [--profile <id>]

Enabling stages the add-on into its own store dir (STORE/<id>/...) and
writes its binds/Lua into the profile's hypr/shellhub_addons.lua, which the
profile's hyprland.lua loads. Each of the add-on's paths then goes one of
two ways (split()):

- inside a path the profile owns (caelestia-hud's modules/background inside
  cykler-caelestia's quickshell/caelestia): copied into the profile's staged
  tree by re-staging the profile; disabling re-stages it without them.
- anywhere else: symlinked into ~/.config while the profile is active, like
  the profile's own paths. A path under an [addon].seed key the profile
  doesn't own links the whole key instead; the add-on's stage fills it from
  the seed source first (plain caelestia runs from /etc/xdg/quickshell/
  caelestia, so caelestia-hud gets a full user copy, as upstream's
  install.sh does).

The list of enabled add-ons per profile is kept in state.json["addons"].
"""
from __future__ import annotations

from . import recipe, stage, switch as sw

ADDON_HOOK = """
-- shell-hub: enabled add-ons (generated; `shell-hub addon enable/disable`)
do
  local d = debug.getinfo(1, "S").source:match("^@(.*)/[^/]+$") or "."
  local f = io.open(d .. "/shellhub_addons.lua", "r")
  if f then f:close(); dofile(d .. "/shellhub_addons.lua") end
end
"""


def attaches(a: recipe.Recipe, profile: str) -> bool:
    """[addon].attach: "all", one profile id, or a list of ids. A profile
    also takes the add-ons of its parent (a fork takes its shell's)."""
    attach = a.get("addon", "attach", default="all")
    targets = [attach] if isinstance(attach, str) else list(attach)
    p = recipe.load(profile)
    return "all" in targets or profile in targets or (bool(p.parent) and p.parent in targets)


def _enabled(st: dict, profile: str) -> list[str]:
    return st.setdefault("addons", {}).setdefault(profile, [])


def write_addons_lua(profile: str, ids: list[str]) -> None:
    hypr = stage.store_path(profile, "hypr")
    if not hypr.is_dir():
        return
    main = hypr / "hyprland.lua"
    if not ids:
        # last add-on gone: leave the profile's config as it was
        (hypr / "shellhub_addons.lua").unlink(missing_ok=True)
        if main.exists() and ADDON_HOOK in main.read_text():
            main.write_text(main.read_text().replace(ADDON_HOOK, ""))
        return
    parts = []
    for aid in ids:
        a = recipe.load(aid)
        parts.append(f"-- add-on {aid}\n" + stage.profile_lua(a))
    (hypr / "shellhub_addons.lua").write_text("\n".join(parts))
    if main.exists() and "shellhub_addons.lua" not in main.read_text():
        with open(main, "a") as fh:
            fh.write(ADDON_HOOK)


def split(a: recipe.Recipe, p: recipe.Recipe) -> tuple[list[str], list[str]]:
    """(paths to link, paths to copy into the profile's tree) for add-on a on profile p."""
    owned = p.owned_paths()
    seeds = list((a.get("addon", "seed", default={}) or {}).keys())
    links: list[str] = []
    overlays: list[str] = []
    for to in a.owned_paths():
        if any(to == o or to.startswith(o.rstrip("/") + "/") for o in owned):
            overlays.append(to)
            continue
        key = next((k for k in seeds if to.startswith(k.rstrip("/") + "/")), None)
        x = key or to
        if x not in links:
            links.append(x)
    return links, overlays


def enable(aid: str, profile: str | None = None) -> None:
    with sw.exclusive(f"addon enable {aid}"):
        _enable(aid, profile)


def disable(aid: str, profile: str | None = None) -> None:
    with sw.exclusive(f"addon disable {aid}"):
        _disable(aid, profile)


def _enable(aid: str, profile: str | None = None) -> None:
    a = recipe.load(aid)
    if a.group != "addon":
        raise SystemExit(f"{aid} is not an add-on")
    st = sw.read_state()
    profile = profile or st.get("active")
    if not profile:
        raise SystemExit("no active profile")
    if not attaches(a, profile):
        raise SystemExit(f"{aid} attaches to {a.get('addon', 'attach', default='all')}, not {profile}")
    if a.get("addon", "system", default=False):
        raise SystemExit(f"{aid} is a system-wide add-on; install it with the installer")
    p = recipe.load(profile)
    links, overlays = split(a, p)
    if overlays and p.data.get("adopt"):
        raise SystemExit(f"{aid} puts files inside {profile}'s own tree ({', '.join(overlays)}); "
                         f"that needs a staged profile, and {profile} is adopted")
    if a.files or a.get("addon", "seed", default={}):
        stage.stage(a)  # builds STORE/<aid>
    ids = _enabled(st, profile)
    if aid not in ids:
        ids.append(aid)
    sw.write_state(st)                     # the re-stage below reads it
    if overlays:
        stage.stage(p)
        sw.log(f"  restaged {profile} with {aid}: {', '.join(overlays)}")
    write_addons_lua(profile, ids)
    st = sw.read_state()
    if st.get("active") == profile:
        sw.link_profile(aid, links, False)
        st["owned"] = sorted(set(st.get("owned", [])) | set(links))
        sw.write_state(st)
        sw.hypr_reload()
        for c in a.start:
            sw.hypr_exec(c)
    sw.log(f"addon {aid} enabled for {profile}")


def _disable(aid: str, profile: str | None = None) -> None:
    a = recipe.load(aid)
    st = sw.read_state()
    profile = profile or st.get("active")
    if not profile:
        raise SystemExit("no active profile")
    p = recipe.load(profile)
    links, overlays = split(a, p)
    ids = _enabled(st, profile)
    if aid not in ids:
        # nothing of it is there: stopping its patterns or unlinking its
        # paths would only touch what isn't its
        raise SystemExit(f"{aid} is not enabled for {profile}")
    ids.remove(aid)
    sw.write_state(st)
    active = st.get("active") == profile
    if active:
        sw.stop(a.stop)
        sw.unlink_profile(links, False)
        st["owned"] = [o for o in st.get("owned", []) if o not in links]
        sw.write_state(st)
    if overlays:
        stage.stage(p)
        sw.log(f"  restaged {profile} without {aid}")
    write_addons_lua(profile, ids)
    if active:
        sw.hypr_reload()
    sw.log(f"addon {aid} disabled for {profile}")


def addon_paths(profile: str) -> list[tuple[str, list[str]]]:
    """(addon id, paths to link) for the add-ons enabled on a profile; used
    by switch. Paths copied into the profile's tree aren't linked. An add-on
    whose recipe is gone is skipped (with a warning), not a failed switch."""
    st = sw.read_state()
    p = recipe.load(profile)
    out = []
    for aid in st.get("addons", {}).get(profile, []):
        try:
            a = recipe.load(aid)
        except (OSError, ValueError) as e:
            sw.log(f"  WARNING add-on {aid} enabled for {profile} can't be read ({e}); skipped")
            continue
        out.append((aid, split(a, p)[0]))
    return out

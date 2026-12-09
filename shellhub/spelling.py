"""American spelling for the text shell-hub shows and writes.

Shells name their options in their own spelling (caelestia's
`background.visualiser`, `favouriteApps`). Keys, file names and ids keep
that spelling, since the shell reads them; `american()` changes only text
meant for people: labels, help and descriptions.
"""
from __future__ import annotations

import re

WORDS = {
    "colour": "color", "colours": "colors", "coloured": "colored", "colouring": "coloring",
    "colourful": "colorful", "uncoloured": "uncolored", "recolour": "recolor",
    "recoloured": "recolored", "recolours": "recolors",
    "centre": "center", "centres": "centers", "centred": "centered", "centring": "centering",
    "behaviour": "behavior", "behaviours": "behaviors",
    "favourite": "favorite", "favourites": "favorites",
    "licence": "license", "licences": "licenses",
    "grey": "gray", "greys": "grays", "greyed": "grayed",
    "honour": "honor", "honours": "honors", "honoured": "honored",
    "neighbour": "neighbor", "neighbours": "neighbors", "neighbouring": "neighboring",
    "cancelled": "canceled", "cancelling": "canceling",
    "labelled": "labeled", "labelling": "labeling",
    "modelled": "modeled", "modelling": "modeling", "travelling": "traveling",
    "artefact": "artifact", "artefacts": "artifacts",
    "catalogue": "catalog", "catalogues": "catalogs",
    "defence": "defense", "programme": "program", "programmes": "programs",
    "whilst": "while", "amongst": "among",
    "visualiser": "visualizer", "visualisers": "visualizers", "visualise": "visualize",
    "analyse": "analyze", "analysed": "analyzed",     # not "analyses": also the noun
}
# -ise/-isation verbs: recognise, recognised, recognises, recognising, recognisation
for _stem in ("recogn", "initial", "uninitial", "normal", "optim", "author", "custom", "organ",
              "summar", "serial", "minim", "maxim", "priorit", "synchron", "categor",
              "standard", "util", "personal", "real", "special", "apolog", "emphas"):
    for _b, _a in (("ise", "ize"), ("ised", "ized"), ("ises", "izes"), ("ising", "izing"),
                   ("isation", "ization"), ("isations", "izations")):
        WORDS[_stem + _b] = _stem + _a

_ALT = "|".join(sorted(map(re.escape, WORDS), key=len, reverse=True))
_RE = re.compile(r"\b(" + _ALT + r")\b", re.IGNORECASE)
# shown text: leave words that are part of a path, key or id (~/.config/
# caelestia-colours, background.visualiser, bind_behaviour) as they are
_RE_SHOWN = re.compile(r"(?<![\w./~$@-])(" + _ALT + r")(?![\w/~$@-]|\.\w)", re.IGNORECASE)


def _case(src: str, dst: str) -> str:
    if src.isupper() and len(src) > 1:
        return dst.upper()
    if src[:1].isupper():
        return dst[:1].upper() + dst[1:]
    return dst


def american(text: str, *, names: bool = False) -> str:
    """'Favourite Apps' -> 'Favorite Apps'. Whole words only, case kept.
    names=True also changes words joined to others by - . / _ (for files
    whose own names are converted; protect real names before calling)."""
    if not text:
        return text
    return (_RE if names else _RE_SHOWN).sub(lambda m: _case(m.group(), WORDS[m.group().lower()]), text)

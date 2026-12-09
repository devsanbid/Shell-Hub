#!/bin/sh
# shell-hub: show a picture in Ambxst with its own command (`ambxst wallpaper`).
#
#   ambxst.sh PICTURE
#
# Ambxst shows only pictures inside its wallpaper folder (Theme > Wallpapers
# path) and copies any other picture into it. While that folder is still its
# own example folder (in the staged profile), shell-hub puts a link there
# instead of a copy, replacing its previous link, so the folder never fills
# up. A folder of yours is never written to: a picture from outside it is
# refused rather than copied in.
set -eu
pic=$1
dir=$(python3 -c 'import json, os, sys
print(os.path.expanduser(json.load(open(sys.argv[1])).get("wallPath", "")))' "$HOME/.cache/ambxst/wallpapers.json")
[ -n "$dir" ] || { echo "Ambxst has no wallpaper folder yet" >&2; exit 1; }
case $pic in
  "$dir"/*) exec ambxst wallpaper "$pic" ;;
esac
example=$(realpath -e "$HOME/.local/src/ambxst/assets/wallpapers_example")
if [ "$(realpath -e "$dir")" != "$example" ]; then
  echo "Ambxst's folder is $dir: pick a picture from it (Ambxst would copy this one in)" >&2
  exit 1
fi
name="shell-hub-$(basename "$pic")"
if [ "$(readlink "$example/$name" 2>/dev/null || true)" != "$pic" ]; then
  find "$example" -maxdepth 1 -type l -name 'shell-hub-*' -delete
  ln -s "$pic" "$example/$name"
fi
exec ambxst wallpaper "$dir/$name"

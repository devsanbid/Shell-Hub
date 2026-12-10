#!/usr/bin/env bash
# shell-hub: libcava headers for building the Caelestia forks' C++ plugin,
# without installing libcava-devel system-wide.
#
# libcava-devel's /usr/lib64/libcava.so clashes with the one astal-libs ships
# (the AGS shells need astal-libs), so rpm refuses to install both. This
# unpacks the devel package's headers and pkg-config file into ~/.local and
# points its libcava.so at the system's runtime libcava.so.0 (package libcava).
#
# Use for a build:  PKG_CONFIG_PATH=$HOME/.local/lib64/pkgconfig cmake ...
# Undo:             rm -rf ~/.local/include/cava ~/.local/lib64/libcava.so \
#                          ~/.local/lib64/pkgconfig/libcava.pc
set -euo pipefail
if ! command -v dnf >/dev/null 2>&1; then
  echo "This unpacks Fedora's libcava-devel. On Arch, the AUR libcava package already ships" >&2
  echo "the headers and pkg-config file, so there is nothing to unpack." >&2
  exit 1
fi
[ -e /usr/lib64/libcava.so.0 ] || { echo "Install libcava first (tools/install-deps.sh does)." >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
dnf download -q --destdir "$work" libcava-devel
rpm="$(ls "$work"/libcava-devel-*.rpm)"
mkdir "$work/root"
(cd "$work/root" && rpm2cpio "$rpm" | cpio -idm --quiet)

prefix="$HOME/.local"
mkdir -p "$prefix/include" "$prefix/lib64/pkgconfig"
rm -rf "$prefix/include/cava"
cp -r "$work/root/usr/include/cava" "$prefix/include/cava"
ln -sfn /usr/lib64/libcava.so.0 "$prefix/lib64/libcava.so"
sed -e "s#^prefix=.*#prefix=$prefix#" \
    -e 's#^libdir=.*#libdir=${prefix}/lib64#' \
    -e 's#^includedir=.*#includedir=${prefix}/include#' \
    "$work/root/usr/lib64/pkgconfig/libcava.pc" > "$prefix/lib64/pkgconfig/libcava.pc"
echo "libcava headers in $prefix/include/cava; use PKG_CONFIG_PATH=$prefix/lib64/pkgconfig"

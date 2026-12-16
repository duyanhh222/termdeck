#!/bin/bash
# Build termdeck_<version>_all.deb with dpkg-deb only. Usage: packaging/build-deb.sh [outdir]
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
OUT=${1:-dist}
ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT

PY=$ROOT/usr/lib/python3/dist-packages
install -d "$PY" "$ROOT/usr/bin" "$ROOT/usr/libexec" "$ROOT/usr/share/termdeck" \
    "$ROOT/usr/share/applications" "$ROOT/usr/share/polkit-1/actions" \
    "$ROOT/usr/share/icons/hicolor/scalable/apps" "$ROOT/usr/share/doc/termdeck" "$ROOT/DEBIAN"

# python package, without caches
tar --exclude='__pycache__' --exclude='*.pyc' -cf - termdeck | tar -xf - -C "$PY"

cat > "$ROOT/usr/bin/termdeck" <<'SH'
#!/usr/bin/python3
import sys
from termdeck.app import main
sys.exit(main())
SH
chmod 755 "$ROOT/usr/bin/termdeck"

install -m 755 data/termdeck-helper data/termdeck-askpass "$ROOT/usr/libexec/"
install -m 644 data/shell-hook.bash data/shell-hook.zsh data/style.css "$ROOT/usr/share/termdeck/"
install -m 644 data/com.kiaisoft.termdeck.desktop "$ROOT/usr/share/applications/"
install -m 644 data/com.kiaisoft.termdeck.policy "$ROOT/usr/share/polkit-1/actions/"
install -m 644 data/icons/com.kiaisoft.termdeck.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/"
install -m 644 README.md "$ROOT/usr/share/doc/termdeck/"

# normalise permissions: dirs 755, files 644, executables 755
chmod 755 "$ROOT"
find "$ROOT/usr" -type d -exec chmod 755 {} +
find "$ROOT/usr" -type f ! -path "*/bin/*" ! -path "*/libexec/*" -exec chmod 644 {} +

SIZE=$(du -sk "$ROOT/usr" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<CTL
Package: termdeck
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5), gir1.2-vte-3.91, gir1.2-secret-1, python3-psutil, python3-paramiko, openssh-client, pkexec | policykit-1
Recommends: zenity, nautilus
Maintainer: TermDeck <termdeck@localhost>
Description: Terminal with resource monitor, safe cleaner and SSH file transfer
 A GTK 4 terminal for Ubuntu that also shows which processes use RAM/CPU,
 what fills the disk, finds junk that is safe to delete and idle processes,
 keeps a list of SSH hosts, and moves files over the terminal's own SSH
 connection (SFTP over ControlMaster) without scp.
CTL

cat > "$ROOT/DEBIAN/postinst" <<'SH'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
    command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
fi
SH
cp "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"
sed -i 's/if \[ "\$1" = configure \]; then/if [ "$1" = remove ] || [ "$1" = purge ]; then/' "$ROOT/DEBIAN/postrm"
chmod 755 "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"

mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$ROOT" "$OUT/termdeck_${VERSION}_all.deb" >/dev/null
echo "$OUT/termdeck_${VERSION}_all.deb"

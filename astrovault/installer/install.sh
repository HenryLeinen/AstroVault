#!/bin/sh
# Installs or updates AstroVault on Linux and macOS, for the current user and without administrator rights.
#
#   install:    curl -LsSf https://raw.githubusercontent.com/HenryLeinen/AstroVault/main/astrovault/installer/install.sh | sh
#   uninstall:  sh ~/.local/lib/astrovault/uninstall.sh
#
# Everything goes to ~/.local/lib/astrovault: a Python of its own and the program. In addition there is a menu entry
# and the command ~/.local/bin/astrovault. The catalog lies elsewhere and is never touched, and neither are your images.
set -eu

REPOSITORY=HenryLeinen/AstroVault
UV=0.14.0
PYTHON=3.13

say() { printf '%s\n' "$*"; }
fail() { say "AstroVault: $*" >&2; exit 1; }

fetch() { # address, file
    if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then wget -q -O "$2" "$1"
    else fail "curl or wget is needed. Install one of them and try again."
    fi || fail "The download of $1 failed. Check your Internet connection and try again."
}

checksum() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d ' ' -f 1; else shasum -a 256 "$1" | cut -d ' ' -f 1; fi
}

uninstall() {
    [ -f "$program/.astrovault" ] || fail "AstroVault is not installed in $program."
    if [ -x "$program/current/bin/astrovault" ]; then
        "$program/current/bin/astrovault" --quit || fail "End AstroVault first, then uninstall it."
    fi
    if [ -L "$command" ] && [ "$(readlink "$command")" = "$program/current/bin/astrovault" ]; then rm -f "$command"; fi
    if [ "$system" = Darwin ]; then
        # Only the app made by this installer.
        if grep -q "$identifier" "$app/Contents/Info.plist" 2>/dev/null; then rm -rf "${app:?}/Contents"; rmdir "$app"; fi
    else
        rm -f "$entry" "$icon"
    fi
    # Only what the installer has put there. The ":?" stops the script if the folder were ever unknown.
    rm -rf "${program:?}/versions" "${program:?}/python" "${program:?}/bin" "${program:?}/work"
    rm -f "${program:?}/current" "${program:?}/uninstall.sh" "${program:?}/.astrovault"
    rmdir "$program" 2>/dev/null || true
    say "AstroVault was removed. Your images were not touched, and the catalog is kept."
    if [ "$system" = Darwin ]; then say "The catalog is in $HOME/Library/Application Support/AstroVault"
    else say "The catalog is in ${XDG_DATA_HOME:-$HOME/.local/share}/astrovault"; fi
}

main() {
    [ -n "${HOME:-}" ] || fail "HOME is not set."
    [ "$(id -u)" != 0 ] || [ -n "${ASTROVAULT_ALLOW_ROOT:-}" ] || fail "Run this as the user who will use AstroVault, without sudo."
    system=$(uname -s)
    program=${ASTROVAULT_PROGRAM:-$HOME/.local/lib/astrovault}
    case "$program" in
        /*/*) ;;
        *) fail "ASTROVAULT_PROGRAM has to be the full path of a folder for AstroVault alone.";;
    esac
    command=$HOME/.local/bin/astrovault
    identifier=io.github.henryleinen.astrovault
    app=$HOME/Applications/AstroVault.app
    entry=${XDG_DATA_HOME:-$HOME/.local/share}/applications/astrovault.desktop
    icon=${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/512x512/apps/astrovault.png
    if [ "${1:-}" = --uninstall ]; then uninstall; return; fi

    case "$system $(uname -m)" in
        'Linux x86_64') target=x86_64-unknown-linux-gnu; sum=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9;;
        'Linux aarch64') target=aarch64-unknown-linux-gnu; sum=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef;;
        'Darwin x86_64') target=x86_64-apple-darwin; sum=07fdb9ee2c47f75a690aa112499a47795d16f4d4c6003e1fb039d129a7f75f45;;
        'Darwin arm64') target=aarch64-apple-darwin; sum=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1;;
        *) fail "This computer ($system $(uname -m)) is not supported.";;
    esac
    # Never into a folder that holds something else.
    if [ -e "$program" ] && [ ! -f "$program/.astrovault" ] && [ -n "$(ls -A "$program")" ]; then fail "$program holds other files. Nothing was changed."; fi
    mkdir -p "$program/bin" "$program/versions" "$program/work"
    : > "$program/.astrovault"
    work=$(mktemp -d "$program/work/XXXXXX")
    trap 'rm -rf "${program:?}/work"' EXIT
    trap 'exit 1' INT TERM

    if [ -n "${ASTROVAULT_SOURCE:-}" ]; then
        source=$ASTROVAULT_SOURCE; version=local
    else
        fetch "https://api.github.com/repos/$REPOSITORY/releases/latest" "$work/release.json"
        version=$(sed -n 's/.*"tag_name": *"v\([0-9][0-9.]*\)".*/\1/p' "$work/release.json" | head -n 1)
        [ -n "$version" ] || fail "The latest version could not be found. Try again later."
        source=https://github.com/$REPOSITORY/archive/refs/tags/v$version.zip
    fi

    if [ "$("$program/bin/uv" --version 2>/dev/null | cut -d ' ' -f 2)" != "$UV" ]; then
        say "Preparing the installation ..."
        fetch "https://github.com/astral-sh/uv/releases/download/$UV/uv-$target.tar.gz" "$work/uv.tar.gz"
        [ "$(checksum "$work/uv.tar.gz")" = "$sum" ] || fail "The downloaded installation tool is damaged. Try again."
        tar -xzf "$work/uv.tar.gz" -C "$work"
        mv -f "$work/uv-$target/uv" "$program/bin/uv"
    fi
    export UV_PYTHON_INSTALL_DIR="$program/python" UV_CACHE_DIR="$work/cache" UV_NO_CONFIG=1 UV_PYTHON_INSTALL_BIN=0
    unset VIRTUAL_ENV PYTHONHOME PYTHONPATH || true

    say "Installing AstroVault $version. This can take a few minutes ..."
    # Beside the version in use, which stays as it is until the new one is complete.
    name=$version-$(date +%Y%m%d%H%M%S)
    fresh=$program/versions/$name
    if ! { "$program/bin/uv" venv --quiet --managed-python --python "$PYTHON" "$fresh" &&
           "$program/bin/uv" pip install --quiet --python "$fresh/bin/python" "$source" &&
           "$fresh/bin/astrovault" --version; }; then
        rm -rf "${program:?}/versions/${name:?}"
        fail "The installation failed. Nothing was changed."
    fi
    package=$("$fresh/bin/python" -c 'import astrovault, os; print(os.path.dirname(astrovault.__file__))')

    if [ -x "$program/current/bin/astrovault" ]; then
        "$program/current/bin/astrovault" --quit || say "Restart AstroVault to use the new version."
    fi
    old=$(readlink "$program/current" 2>/dev/null || true)
    ln -sfn "$fresh" "$program/current"
    for folder in "$program"/versions/*; do
        [ "$folder" = "$fresh" ] || rm -rf "${program:?}/versions/$(basename "$folder")"
    done
    # Without arguments, the copy removes AstroVault.
    sed 's/^main "\$@"$/main --uninstall/' "$package/installer/install.sh" > "$program/uninstall.sh"

    mkdir -p "$(dirname "$command")"
    if { [ ! -e "$command" ] && [ ! -L "$command" ]; } || [ "$(readlink "$command" 2>/dev/null)" = "$program/current/bin/astrovault" ]; then
        ln -sfn "$program/current/bin/astrovault" "$command"
    fi
    if [ "$system" = Darwin ]; then make_app; else make_entry; fi

    say ""
    if [ -n "$old" ]; then say "AstroVault was updated. Your catalog is unchanged."; else say "AstroVault is installed."; fi
    if [ "$system" = Darwin ]; then say "Start it: AstroVault in the Applications folder of your home folder, or with Spotlight."
    else say "Start it: AstroVault in your application menu."; fi
    say "Or enter: \"$program/current/bin/astrovault\" --open"
    say "Update: run the installation again. Remove: sh \"$program/uninstall.sh\""
}

make_entry() {
    mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
    cp "$package/static/icon.png" "$icon"
    cat > "$entry" <<END
[Desktop Entry]
Type=Application
Name=AstroVault
Comment=Catalog of your astrophotography archive
Exec="$program/current/bin/astrovault" --open
Icon=$icon
Terminal=false
Categories=Education;Science;Astronomy;
END
    if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database -q "$(dirname "$entry")" 2>/dev/null || true; fi
}

make_app() {
    if [ -e "$app" ] && ! grep -q "$identifier" "$app/Contents/Info.plist" 2>/dev/null; then
        say "$app is another program and was left as it is."
        return
    fi
    mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
    "$fresh/bin/python" -c 'import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2])' "$package/static/icon.png" "$app/Contents/Resources/AstroVault.icns"
    cat > "$app/Contents/Info.plist" <<END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>$identifier</string>
<key>CFBundleName</key><string>AstroVault</string>
<key>CFBundleExecutable</key><string>AstroVault</string>
<key>CFBundleIconFile</key><string>AstroVault</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>LSUIElement</key><true/>
<key>NSRemovableVolumesUsageDescription</key><string>AstroVault reads the image folders that you add.</string>
<key>NSNetworkVolumesUsageDescription</key><string>AstroVault reads the image folders that you add.</string>
<key>NSDocumentsFolderUsageDescription</key><string>AstroVault reads the image folders that you add.</string>
<key>NSDesktopFolderUsageDescription</key><string>AstroVault reads the image folders that you add.</string>
<key>NSDownloadsFolderUsageDescription</key><string>AstroVault reads the image folders that you add.</string>
</dict></plist>
END
    printf '#!/bin/sh\nexec "%s/current/bin/astrovault" --open\n' "$program" > "$app/Contents/MacOS/AstroVault"
    chmod +x "$app/Contents/MacOS/AstroVault"
}

# At the very end, so that an incomplete download does nothing.
main "$@"

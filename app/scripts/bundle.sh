#!/bin/sh
# Build Freefall.app and FixtureApp.app into app/build/.
#
#   scripts/bundle.sh                  release build, ad-hoc signature
#   FREEFALL_CONFIG=debug scripts/bundle.sh debug build (faster, smaller disk use)
#   FREEFALL_SIGN_ID="Developer ID Application: Name (TEAMID)" scripts/bundle.sh
#                                      Developer ID signature with hardened runtime
#                                      and a secure timestamp (ready to notarize)
#   FREEFALL_LOCAL_SIGN=1 scripts/bundle.sh
#                                      stable self-signed identity from
#                                      local-identity.sh, so macOS keeps the app's
#                                      privacy permissions across rebuilds (this Mac only)
#
# Notarization is a separate, manual step (xcrun notarytool); this script never
# uploads anything.
set -eu
cd "$(dirname "$0")/.."

CONFIG="${FREEFALL_CONFIG:-release}"
SIGN_ID="${FREEFALL_SIGN_ID:-}"
OUT="build"
# A secure timestamp needs a certificate Apple's timestamp server accepts; a local one has none.
TIMESTAMP="--timestamp"
SIGN_KC=""
# The user's keychain search list, one path per line, without the quotes
# `security list-keychains` prints around each.
keychains() { security list-keychains -d user | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'; }
# Set the search list to the paths on stdin, each one argument (never eval).
set_keychains() {
  set --
  while IFS= read -r kc; do
    [ -n "$kc" ] && set -- "$@" "$kc"
  done
  security list-keychains -d user -s "$@"
}
if [ -z "$SIGN_ID" ] && [ "${FREEFALL_LOCAL_SIGN:-0}" = 1 ]; then
  # Read before local-identity.sh: creating its keychain adds it to the list.
  OLD_KCS="$(keychains)"
  trap 'printf "%s\n" "$OLD_KCS" | set_keychains' EXIT
  SIGN_ID="$(scripts/local-identity.sh)"
  TIMESTAMP="--timestamp=none"
  SIGN_KC="$HOME/Library/Keychains/freefall-signing.keychain-db"
  # codesign only finds identities on the user's keychain search list, so add
  # the signing keychain while this script runs; the trap puts the list back.
  printf '%s\n%s\n' "$OLD_KCS" "$SIGN_KC" | set_keychains
fi

sign() {
  if [ -n "$SIGN_KC" ]; then codesign --keychain "$SIGN_KC" "$@"; else codesign "$@"; fi
}

echo "==> swift build -c $CONFIG (FreefallApp, FixtureApp, freefall-client)"
swift build -c "$CONFIG" --product FreefallApp
swift build -c "$CONFIG" --product FixtureApp
swift build -c "$CONFIG" --product freefall-client
BIN="$(swift build -c "$CONFIG" --show-bin-path)"

# App Intents metadata (Shortcuts, Siri): generated from the Swift const-value
# files SwiftPM already emitted. Needs full Xcode; skipped with a note otherwise.
app_intents_metadata() {
  res="$1"
  command -v xcrun >/dev/null 2>&1 || return 0
  xcrun --find appintentsmetadataprocessor >/dev/null 2>&1 || return 0
  xcode_ver="$(xcodebuild -version 2>/dev/null | awk '/Build version/ {print $3}')"
  [ -n "$xcode_ver" ] || return 0
  ai_tmp="$(mktemp -d)"
  find Sources/FreefallApp -name '*.swift' | sort > "$ai_tmp/sources"
  bin_parent="$(dirname "$(dirname "$(swift build -c "$CONFIG" --show-bin-path)")")"
  find "$bin_parent/Intermediates.noindex" \
    -path "*/$CONFIG/FreefallApp*.build/Objects-normal/*/*.swiftconstvalues" 2>/dev/null | sort > "$ai_tmp/consts" || true
  if [ ! -s "$ai_tmp/consts" ]; then
    find .build -name '*.swiftconstvalues' 2>/dev/null | sort > "$ai_tmp/consts" || true
  fi
  if [ -s "$ai_tmp/consts" ]; then
    tc="$(dirname "$(dirname "$(xcrun --find appintentsmetadataprocessor)")")"
    if xcrun appintentsmetadataprocessor --output "$res" --toolchain-dir "$tc" --module-name FreefallApp \
      --sdk-root "$(xcrun --show-sdk-path)" --xcode-version "$xcode_ver" --platform-family macOS \
      --deployment-target 14.0 --target-triple "$(uname -m)-apple-macos14.0" \
      --source-file-list "$ai_tmp/sources" --swift-const-vals-list "$ai_tmp/consts" --force >/dev/null 2>&1; then
      echo "    extracted App Intents metadata (Shortcuts, Siri)"
    fi
  fi
  rm -rf "$ai_tmp"
}

make_app() {
  name="$1"; exe="$2"; plist="$3"; ents="$4"; icon="${5:-}"
  app="$OUT/$name.app"
  rm -rf "$app"
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
  cp "$BIN/$exe" "$app/Contents/MacOS/$name"
  cp "$plist" "$app/Contents/Info.plist"
  if [ -n "$icon" ]; then
    cp "$icon" "$app/Contents/Resources/$(basename "$icon")"
  fi
  if [ "$name" = "Freefall" ]; then
    app_intents_metadata "$app/Contents/Resources"
  fi
  printf 'APPL????' > "$app/Contents/PkgInfo"
  if [ -n "$SIGN_ID" ]; then
    sign --force --options runtime "$TIMESTAMP" --entitlements "$ents" --sign "$SIGN_ID" "$app"
  else
    codesign --force --options runtime --entitlements "$ents" --sign - "$app"
  fi
  codesign --verify --strict "$app"
  echo "    built $app ($(codesign -dv "$app" 2>&1 | grep -E '^(Identifier|Signature)' | tr '\n' ' '))"
}

mkdir -p "$OUT"
make_app "Freefall" FreefallApp Resources/Freefall-Info.plist Resources/Freefall.entitlements Resources/AppIcon.icns
make_app "FixtureApp" FixtureApp Resources/FixtureApp-Info.plist Resources/FixtureApp.entitlements
# Headless client next to the apps, same signature.
cp "$BIN/freefall-client" "$OUT/freefall-client"
if [ -n "$SIGN_ID" ]; then
  sign --force --options runtime "$TIMESTAMP" --sign "$SIGN_ID" "$OUT/freefall-client"
else
  codesign --force --options runtime --sign - "$OUT/freefall-client"
fi

plutil -lint "$OUT/Freefall.app/Contents/Info.plist" "$OUT/FixtureApp.app/Contents/Info.plist" >/dev/null
echo "==> done: $OUT/Freefall.app $OUT/FixtureApp.app $OUT/freefall-client"
if [ -z "$SIGN_ID" ]; then
  echo "    ad-hoc signed; set FREEFALL_SIGN_ID to sign with a Developer ID (then notarize with xcrun notarytool)"
  echo "    rebuilding drops macOS permissions; FREEFALL_LOCAL_SIGN=1 (make app-stable) keeps them"
fi

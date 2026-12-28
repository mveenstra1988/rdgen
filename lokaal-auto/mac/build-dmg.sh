#!/bin/bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/bundle"
PROJECT="$(cd "$HERE/.." && pwd)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
OUT="$PROJECT/dist"
APP="$STAGE/VIT AI system.app"
RES="$APP/Contents/Resources"

mkdir -p "$OUT" "$APP/Contents/MacOS" "$RES/lokaal-auto"
cp "$SRC/Info.plist" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $(date +%Y%m%d%H%M)" "$APP/Contents/Info.plist"
cp "$SRC/AppIcon.icns" "$RES/AppIcon.icns"
cp "$SRC/start-app.sh" "$RES/start-app.sh"
chmod +x "$RES/start-app.sh"

clang -O2 -arch arm64 -arch x86_64 -mmacosx-version-min=13.0 \
  -o "$APP/Contents/MacOS/LokaalAuto" "$HERE/launcher.c"

cp -R "$PROJECT/app" "$PROJECT/web" "$PROJECT/bundled-skills" "$PROJECT/requirements.txt" "$PROJECT/start.sh" "$PROJECT/README.md" \
  "$RES/lokaal-auto/"
find "$RES/lokaal-auto" -name __pycache__ -type d -prune -exec rm -rf {} +

codesign --force --sign - "$APP"

ln -s /Applications "$STAGE/Applications"

DMG="$OUT/VIT-AI-system.dmg"
rm -f "$DMG"
if command -v hdiutil >/dev/null 2>&1; then
  hdiutil create -volname "VIT AI system" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
else
  echo "hdiutil ontbreekt. Bouw de DMG op een Mac met: bash mac/build-dmg.sh" >&2
  exit 1
fi
echo "$DMG"

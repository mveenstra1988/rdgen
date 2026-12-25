#!/bin/bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP_SRC="$HERE/VIT AI system.app"
PROJECT="$(cd "$HERE/.." && pwd)"
STAGE="$(mktemp -d)"
OUT="$PROJECT/dist"
APP="$STAGE/VIT AI system.app"

mkdir -p "$OUT" "$APP/Contents/MacOS" "$APP/Contents/Resources/lokaal-auto"
cp "$APP_SRC/Contents/Info.plist" "$APP/Contents/Info.plist"
cp "$APP_SRC/Contents/MacOS/LokaalAuto" "$APP/Contents/MacOS/LokaalAuto"
chmod +x "$APP/Contents/MacOS/LokaalAuto"

mkdir -p "$APP/Contents/Resources/lokaal-auto"
cp -R "$PROJECT/app" "$PROJECT/web" "$PROJECT/bundled-skills" "$PROJECT/requirements.txt" "$PROJECT/start.sh" "$PROJECT/README.md" \
  "$APP/Contents/Resources/lokaal-auto/"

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

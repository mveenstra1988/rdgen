import plistlib
import subprocess
from pathlib import Path

MAC = Path(__file__).resolve().parent.parent / "mac"


def test_mac_app_has_icon_and_native_launcher():
    info = plistlib.loads((MAC / "bundle" / "Info.plist").read_bytes())
    icon = MAC / "bundle" / f"{info['CFBundleIconFile']}.icns"
    assert icon.read_bytes()[:4] == b"icns"
    assert info["CFBundleExecutable"] == "LokaalAuto"
    assert "start-app.sh" in (MAC / "launcher.c").read_text(encoding="utf-8")
    build = (MAC / "build-dmg.sh").read_text(encoding="utf-8")
    assert "launcher.c" in build and "AppIcon.icns" in build
    assert not list(MAC.glob("*.app"))


def test_mac_start_script_keeps_venv_outside_bundle():
    script = MAC / "bundle" / "start-app.sh"
    subprocess.run(["bash", "-n", str(script)], check=True)
    text = script.read_text(encoding="utf-8")
    assert 'VENV="$SUPPORT/venv"' in text
    assert "/usr/bin/open -n -W" in text

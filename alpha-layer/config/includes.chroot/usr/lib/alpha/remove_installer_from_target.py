#!/usr/bin/env python3
"""Remove installer-only files from the installed ALPHA target after Calamares runs."""
from pathlib import Path
import re
import shutil

MENU = Path("/etc/xdg/openbox/menu.xml")
INSTALLER_FILES = (
    Path("/usr/share/applications/calamares-install-debian.desktop"),
    Path("/usr/share/applications/calamares.desktop"),
)
CALAMARES_CONFIG = Path("/etc/calamares")
SELF = Path("/usr/lib/alpha/remove_installer_from_target.py")


def remove_installer_menu_item(text):
    return re.sub(
        r'\s*<item label="Instalar ALPHA OS">.*?</item>\s*',
        "\n",
        text,
        flags=re.DOTALL,
    )


def main():
    if MENU.is_file():
        text = MENU.read_text(encoding="utf-8")
        cleaned = remove_installer_menu_item(text)
        if cleaned != text:
            MENU.write_text(cleaned, encoding="utf-8")
    for path in INSTALLER_FILES:
        path.unlink(missing_ok=True)
    if CALAMARES_CONFIG.exists():
        shutil.rmtree(CALAMARES_CONFIG)
    SELF.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

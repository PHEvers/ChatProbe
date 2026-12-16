"""Versão distribuída com o código-fonte e com o executável."""

import re
import sys
from pathlib import Path
from datetime import date


RESOURCE_ROOT = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]


def load_release_label(root=RESOURCE_ROOT):
    label = (root / "VERSION").read_text(encoding="ascii").strip()
    match = re.fullmatch(r"(?:(\d{2})\.(\d{2})\.(\d{4})-)?"
                         r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", label)
    if not match:
        raise ValueError("Use DD.MM.AAAA-MAJOR.MINOR.PATCH em VERSION.")
    day, month, year = match.groups()[:3]
    if year:
        date(int(year), int(month), int(day))
    return label


def load_version(root=RESOURCE_ROOT):
    return load_release_label(root).rsplit("-", 1)[-1]


RELEASE_LABEL = load_release_label()
VERSION = RELEASE_LABEL.rsplit("-", 1)[-1]


def windows_resource(version):
    parts = tuple(map(int, version.split("."))) + (0,)
    if any(part > 65535 for part in parts):
        raise ValueError("Os componentes do recurso Windows devem caber em 16 bits.")
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={parts}, prodvers={parts}, mask=0x3f,
                    flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'ChatProbe'),
      StringStruct('ProductName', 'ChatProbe'),
      StringStruct('FileVersion', {version!r}),
      StringStruct('ProductVersion', {version!r})
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


if __name__ == "__main__":
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(windows_resource(VERSION), encoding="utf-8")
    else:
        print(RELEASE_LABEL)

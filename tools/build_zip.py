"""Build the two W76G2 manual installation ZIPs from the current Git commit."""

import io
import json
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "custom_components/robam_roki/"
PANEL = "w76g2-panel.js"


def build(out: Path) -> None:
    # Only committed files. Exclude local overrides, caches and development data.
    snapshot = subprocess.check_output(
        ["git", "-c", "core.autocrlf=false", "archive", "--format=zip", "HEAD",
         COMPONENT, "VERSION", "LICENSE"],
        cwd=ROOT,
    )
    with ZipFile(io.BytesIO(snapshot)) as source:
        files = {
            name: source.read(name)
            for name in source.namelist()
            if name.startswith(COMPONENT)
            and name.endswith((".py", ".json", ".yaml"))
            and "/overrides/" not in name
        }
        files[COMPONENT + "LICENSE"] = source.read("LICENSE")
        panel = files[COMPONENT + PANEL] = source.read(COMPONENT + PANEL)
        version = source.read("VERSION").decode().strip()

    if json.loads(files[COMPONENT + "manifest.json"])["domain"] != "robam_roki":
        raise ValueError("Unexpected integration domain")
    for name in ("__init__.py", "profiles/rxwj-w76g2.yaml", "dishwasher/profiles/w76a_g2.py"):
        if not files[COMPONENT + name]:
            raise ValueError(f"Empty component file: {name}")
    if (f'version="{version}",'.encode() not in files[COMPONENT + "dishwasher/controller.py"]
            or f"const version='{version}';".encode() not in panel):
        raise ValueError("VERSION, controller and dashboard must match")

    out.mkdir(parents=True, exist_ok=True)
    for filename, entries in (
        ("robam_roki.zip", {**files, "www/" + PANEL: panel}),
        ("robam_roki-custom_components.zip",
         {name.removeprefix("custom_components/"): data for name, data in files.items()}),
    ):
        path = out / filename
        with ZipFile(path, "w") as archive:
            for name, data in sorted(entries.items()):
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data, compress_type=ZIP_DEFLATED)
        with ZipFile(path) as archive:
            if archive.testzip() or set(archive.namelist()) != entries.keys():
                raise ValueError(f"Invalid ZIP: {path}")
        print(f"{version}  {path.name}  {len(entries)} files")


if __name__ == "__main__":
    build(ROOT / "dist")

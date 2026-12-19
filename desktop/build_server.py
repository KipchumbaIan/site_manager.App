"""Build the standalone local API executable bundled by Electron."""
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"
SEP = ";"


if __name__ == "__main__":
    PyInstaller.__main__.run([
        str(DESKTOP / "server.py"),
        "--noconfirm",
        "--clean",
        "--name=site-manager-server",
        f"--paths={ROOT}",
        f"--add-data={ROOT / 'static'}{SEP}static",
        f"--add-data={ROOT / 'app' / 'schema.sql'}{SEP}app",
        f"--add-data={ROOT / 'app' / 'schema_postgres.sql'}{SEP}app",
        "--collect-all=reportlab",
        "--collect-all=openpyxl",
        "--collect-all=psycopg",
        f"--distpath={DESKTOP / 'backend-dist'}",
        f"--workpath={DESKTOP / 'pyinstaller-work'}",
        f"--specpath={DESKTOP / 'pyinstaller-work'}",
    ])

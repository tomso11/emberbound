"""Stage only the Emberbound Worker inputs into a new directory."""

import argparse
from pathlib import Path
from shutil import copyfile


CLOUD = Path(__file__).resolve().parent
ROOT = CLOUD.parent
MODULES = (
    "__init__.py", "classifier.py", "cloud_access.py", "cloud_api.py", "cloud_save.py",
    "commitments.py", "content.py", "engine.py", "http_input.py", "rulings.py", "storage.py",
)
WEB_FILES = ("index.html", "app.js", "styles.css")
ASSET_SUFFIXES = {".avif", ".gif", ".ico", ".jpg", ".jpeg", ".png", ".svg", ".webp", ".woff", ".woff2"}


def stage(destination):
    source_files = {
        CLOUD / "package.json": "package.json",
        CLOUD / "pyproject.toml": "pyproject.toml",
        CLOUD / "wrangler.toml": "wrangler.toml",
        CLOUD / "src" / "worker.py": "src/worker.py",
        **{ROOT / "emberbound" / name: f"src/emberbound/{name}" for name in MODULES},
        **{ROOT / "web" / name: f"public/{name}" for name in WEB_FILES},
    }
    assets = ROOT / "web" / "assets"
    for asset in assets.rglob("*"):
        relative = asset.relative_to(assets)
        if asset.is_file() and asset.suffix in ASSET_SUFFIXES and all(not part.startswith(".") for part in relative.parts):
            source_files[asset] = Path("public/assets") / relative
    migrations = CLOUD / "migrations"
    for migration in migrations.glob("*.sql"):
        source_files[migration] = Path("migrations") / migration.name
    for source in source_files:
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"Expected a regular source file at {source.relative_to(ROOT)}.")
    destination.mkdir(mode=0o700)
    for source, relative in source_files.items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
    # Browsers request these conventional icon locations automatically.
    for name in ("favicon.ico", "apple-touch-icon.png"):
        copyfile(destination / "public" / "assets" / name, destination / "public" / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="A new, private directory for the staged Worker.")
    args = parser.parse_args()
    try:
        stage(args.directory)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not stage the Worker. {error}\n")


if __name__ == "__main__":
    main()

"""One-off: sorts an existing download folder into dated subfolders (by file date).

Files of test projects («Тестовий_…») go to «_тимчасові». Nothing is deleted: files are only moved.
By default it only shows the plan; pass --apply to move the files.
Usage: python scripts/tidy_downloads.py [folder] [--apply]
"""
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import downloads  # noqa: E402


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    apply = "--apply" in sys.argv
    root = Path(args[0]) if args else downloads.default_dir()
    moves = []
    for f in sorted(root.iterdir()):
        if not f.is_file():
            continue
        if f.name.lower().startswith(("тест", "test")):
            dest = root / downloads.TEMP_FOLDER
        else:
            dest = root / datetime.fromtimestamp(f.stat().st_mtime).date().isoformat()
        moves.append((f, dest))
    for f, dest in moves:
        print(f"{f.name}  ->  {dest.name}/")
        if apply:
            dest.mkdir(exist_ok=True)
            target = dest / f.name
            if not target.exists():
                shutil.move(str(f), str(target))
    print(f"\n{len(moves)} файлів", "переміщено." if apply else "(це лише план; додайте --apply)")


if __name__ == "__main__":
    main()

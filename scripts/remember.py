"""Register explicitly selected edited projects for matching local recordings."""

import argparse
import json
from pathlib import Path

from backend.adapters.storage import LocalStorageAdapter
from backend.services.projects.memory import remember


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", type=Path, nargs="+")
    args = parser.parse_args()
    storage = LocalStorageAdapter()
    for path in args.projects:
        p = json.loads(path.read_text())
        video = storage.get_upload_path(p["media"]["path"])
        print(path.name, remember(p, video))


if __name__ == "__main__":
    main()

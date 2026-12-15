import copy
import json
import os
import shutil
import threading
import time

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.indexer.dynamic_indexer import DynamicIndexer
from backend.indexer.index_reader import GameSearchIndex


def _clone_index_snapshot(source_path, target_path):
    """
    Create a new index snapshot using hard links where possible.
    Fall back to copying individual files if hard links fail.

    Files modified later must be replaced atomically, not edited
    in place, so the previous index version remains unchanged.
    """
    source_path = Path(source_path).resolve()
    target_path = Path(target_path).resolve()

    target_path.mkdir(parents=True, exist_ok=False)

    for current_root, directories, filenames in os.walk(source_path):
        current_root = Path(current_root)
        relative_path = current_root.relative_to(source_path)
        destination_dir = target_path / relative_path
        destination_dir.mkdir(parents=True, exist_ok=True)

        for directory in directories:
            (destination_dir / directory).mkdir(exist_ok=True)

        for filename in filenames:
            source_file = current_root / filename
            target_file = destination_dir / filename

            try:
                os.link(source_file, target_file)
            except OSError:
                shutil.copy2(source_file, target_file)


class ConcurrentIndexManager:
    """
    Builds new index versions in the background.

    Searches continue using the active index while an update
    is prepared. The active version is saved so it survives
    application restarts.
    """

    def __init__(self, index_dir, versions_dir=None):
        self.index_dir = Path(index_dir).resolve()

        if not self.index_dir.exists():
            raise FileNotFoundError(
                f"Index directory not found: {self.index_dir}"
            )

        if versions_dir is None:
            versions_dir = (
                self.index_dir.parent /
                f"{self.index_dir.name}_versions"
            )

        self.versions_dir = Path(versions_dir).resolve()

        if self.versions_dir == self.index_dir:
            raise ValueError(
                "Versions directory cannot be the active index directory."
            )

        self.versions_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._manifest_path = self.versions_dir / "active_version.json"

        self._active_path = self._load_active_path()
        self._active_engine = GameSearchIndex(self._active_path)

        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="index-update"
        )

        self._next_version = 1
        self._closed = False

        while (
            self.versions_dir /
            f"version_{self._next_version:06d}"
        ).exists():
            self._next_version += 1

    def _load_active_path(self):
        if self._manifest_path.exists():
            try:
                with open(
                    self._manifest_path,
                    "r",
                    encoding="utf-8"
                ) as file:
                    manifest = json.load(file)

                version_name = manifest["active_version"]

                if (
                    not isinstance(version_name, str)
                    or Path(version_name).name != version_name
                    or not version_name.startswith("version_")
                ):
                    raise ValueError("Invalid active version name.")

                version_path = self.versions_dir / version_name

                if version_path.is_dir():
                    return version_path

            except (OSError, ValueError, KeyError, TypeError):
                pass

        return self.index_dir

    def _save_active_version(self, version_name):
        temporary_path = self.versions_dir / "active_version.tmp"

        with open(
            temporary_path,
            "w",
            encoding="utf-8"
        ) as file:
            json.dump(
                {"active_version": version_name},
                file,
                indent=4
            )
            file.flush()
            os.fsync(file.fileno())

        os.replace(temporary_path, self._manifest_path)

    def search(self, query, top_k=10):
        with self._lock:
            engine = self._active_engine

        return engine.search(query, top_k=top_k)

    def add_game_async(self, game):
        if not isinstance(game, dict):
            raise ValueError("Game must be a dictionary.")

        with self._lock:
            if self._closed:
                raise RuntimeError("Index manager is closed.")

        return self._executor.submit(
            self._add_game_to_new_version,
            copy.deepcopy(game)
        )

    def _add_game_to_new_version(self, game):
        started = time.perf_counter()

        with self._lock:
            source_path = self._active_path
            version_number = self._next_version
            self._next_version += 1

        version_name = f"version_{version_number:06d}"
        target_path = self.versions_dir / version_name

        try:
            # Share unchanged files rather than copying the whole index.
            _clone_index_snapshot(source_path, target_path)

            indexer = DynamicIndexer(target_path)
            doc_id = indexer.add_game(game)

            new_engine = GameSearchIndex(target_path)

            # Save the new active version before switching readers.
            self._save_active_version(version_name)

            with self._lock:
                self._active_engine = new_engine
                self._active_path = target_path

            elapsed = time.perf_counter() - started

            return {
                "doc_id": doc_id,
                "version": version_number,
                "update_seconds": elapsed,
                "index_path": str(target_path),
            }

        except Exception:
            if target_path.exists():
                shutil.rmtree(target_path, ignore_errors=True)

            raise

    @property
    def active_index_path(self):
        with self._lock:
            return self._active_path

    def close(self, wait=True):
        with self._lock:
            self._closed = True

        self._executor.shutdown(
            wait=wait,
            cancel_futures=False
        )

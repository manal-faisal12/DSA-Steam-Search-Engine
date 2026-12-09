import threading
from concurrent.futures import ThreadPoolExecutor

import backend.indexer.concurrent_index_manager as manager_module

from backend.indexer.concurrent_index_manager import ConcurrentIndexManager


def test_search_runs_during_background_update_and_survives_restart(
    temporary_index,
    monkeypatch
):
    manager = ConcurrentIndexManager(temporary_index)

    copy_started = threading.Event()
    allow_copy = threading.Event()

    original_copytree = manager_module.shutil.copytree

    def delayed_copytree(*args, **kwargs):
        copy_started.set()

        if not allow_copy.wait(timeout=15):
            raise TimeoutError("Test did not release the background copy.")

        return original_copytree(*args, **kwargs)

    monkeypatch.setattr(
        manager_module.shutil,
        "copytree",
        delayed_copytree
    )

    game = {
        "id": "TRUE_CONCURRENCY_TEST_001",
        "title": "Concurrent Galaxy Explorer",
        "description": (
            "Discover concurrent galaxies and explore distant planets."
        ),
        "short_description": "Explore concurrent galaxies.",
        "genres": ["Adventure"],
        "tags": [],
        "categories": [],
        "developers": [],
        "publishers": []
    }

    try:
        update_future = manager.add_game_async(game)

        # Wait until the background worker begins preparing the new version.
        assert copy_started.wait(timeout=10)

        # Run a search on a separate thread while the update is paused.
        with ThreadPoolExecutor(max_workers=1) as executor:
            search_future = executor.submit(
                manager.search,
                "Guardians Orion"
            )

            old_results = search_future.result(timeout=5)

        assert old_results
        assert old_results[0]["title"] == "Guardians of Orion (Phase 2)"

        # Allow the background update to finish.
        allow_copy.set()

        update_result = update_future.result(timeout=60)

        assert update_result["doc_id"] is not None

        new_results = manager.search("concurrent galaxies")

        assert new_results
        assert new_results[0]["title"] == "Concurrent Galaxy Explorer"

    finally:
        allow_copy.set()
        manager.close()

    # Reopen the manager to verify that the latest version persists.
    restarted_manager = ConcurrentIndexManager(temporary_index)

    try:
        persisted_results = restarted_manager.search("concurrent galaxies")

        assert persisted_results
        assert persisted_results[0]["title"] == "Concurrent Galaxy Explorer"

    finally:
        restarted_manager.close()

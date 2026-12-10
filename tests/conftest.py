import os

import pytest

from archvault.seed import seeded_store


@pytest.fixture(scope="session")
def seed_snapshot(tmp_path_factory):
    d = tmp_path_factory.mktemp("seed")
    store, tokens = seeded_store(str(d / "seed.db"))
    return store, tokens


@pytest.fixture
def env(seed_snapshot, tmp_path):
    """A fresh copy of the seeded database for one test."""
    seed, tokens = seed_snapshot
    db = str(tmp_path / "t.db")
    return seed.copy_to(db), tokens, db

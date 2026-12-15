"""Demo-data seeding package.

Run with ``python -m app.seed`` from the ``backend`` directory. Seeding is
idempotent: re-running only fills in what is missing.
"""

from app.seed.demo import main, seed_identity

__all__ = ["main", "seed_identity"]

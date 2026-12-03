"""CLI script to seed the deterministic synthetic PayPal-shaped dataset."""

import json

from app.data_sync.synthetic import seed_synthetic_dataset
from app.database.connection import SyncSessionLocal


def main() -> None:
    with SyncSessionLocal() as db:
        summary = seed_synthetic_dataset(db)
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()


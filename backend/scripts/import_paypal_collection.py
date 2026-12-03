"""CLI script to import official PayPal OpenAPI specs into the Tool Registry."""

import asyncio
import json
from pathlib import Path

from app.database.connection import AsyncSessionLocal
from app.registry.importer import load_all_paypal_specs
from app.registry.registry import ToolRegistryService


async def run_import(specs_dir: Path) -> dict:
    tools = load_all_paypal_specs(specs_dir)
    async with AsyncSessionLocal() as db:
        service = ToolRegistryService(db)
        await service.bulk_upsert(tools)
        await db.commit()
        stats = await service.get_stats()
    return stats


def main() -> None:
    specs_dir = Path(__file__).resolve().parents[2] / "data" / "paypal_specs"
    stats = asyncio.run(run_import(specs_dir))
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()


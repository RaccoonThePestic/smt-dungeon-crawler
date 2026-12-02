#!/usr/bin/env python3
"""Entry point: python main.py

Install first:  pip install -r requirements.txt
(On Debian/Ubuntu you may need a venv: python -m venv .venv && .venv/bin/pip install -r requirements.txt)
"""
import asyncio
import logging
import os
import sys

# Allow `python main.py` from the project root.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.assets import AssetManager  # noqa: E402
from src.game import Game  # noqa: E402


async def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    assets = AssetManager().load_all()
    if assets.warnings:
        for w in assets.warnings:
            logging.warning(w)
    print("Loaded assets:", assets.list_inventory())
    game = Game(assets=assets)
    await game.run()


if __name__ == "__main__":
    asyncio.run(main())

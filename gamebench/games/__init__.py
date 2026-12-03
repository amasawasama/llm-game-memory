"""Pinned, dependency-free small-game implementations (not OpenSpiel wrappers)."""

from .leduc import Leduc
from .dice import LiarsDice

GAMES = {"leduc": Leduc, "liars_dice": LiarsDice}


def make_game(name: str, seed: int):
    return GAMES[name](seed)

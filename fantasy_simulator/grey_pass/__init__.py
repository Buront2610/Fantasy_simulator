"""The Two Gates of the Grey Pass: a self-contained, replayable Aethoria scenario."""

from .game import act, choices, new_game
from .model import GreyPass
from .storage import load, save

__all__ = ["GreyPass", "act", "choices", "load", "new_game", "save"]

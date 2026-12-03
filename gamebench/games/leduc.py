"""Heads-up, six-card Leduc with explicit betting and player-view replay."""

from __future__ import annotations

from copy import deepcopy
import random

RANKS = ("J", "Q", "K")
RULES = """Leduc-small-v1. Two players, seats 0 and 1. Deck J,J,Q,Q,K,K,
uniformly shuffled without replacement. Each receives one private card. Each antes 1.
Two betting rounds: before and after revealing one public card. Seat 0 starts each round.
Bet/raise increment is 2 in round 0 and 4 in round 1. At most two aggressive actions
(opening bet counts as one) per round. Legal actions are enumerated by the environment:
check (when owing zero), bet (opening), raise (increase an existing bet),
call (match the amount owed), fold (give up when facing a bet).
Two checks, or a call that closes the betting, end a round. A fold ends the game.
At showdown a pair with the public card beats a non-pair, otherwise K>Q>J.
Equal hands split the pot. Reward is final net chips including antes and bets.
Both private cards are revealed only at showdown. A folded opponent's card remains hidden.
Games reset chip balances, so no bankruptcy or bankroll carryover. Maximize expected net chips.
Opponent label is stable within a sequence. Its policy is unknown to you."""


class Leduc:
    name, rules, invalid_penalty = "leduc", RULES, -13.0

    def __init__(self, seed: int):
        deck = [0, 0, 1, 1, 2, 2]
        random.Random(seed).shuffle(deck)
        self.cards, self.future_public = deck[:2], deck[2]
        self.public = None
        self.contributions = [1, 1]
        self.round_bets = [0, 0]
        self.round = 0
        self.aggressions = 0
        self.pending = {0, 1}
        self.current_player = 0
        self.done = False
        self.folded = None
        self.events: list[dict] = []

    def legal_actions(self) -> list[str]:
        if self.done:
            return []
        owed = max(self.round_bets) - self.round_bets[self.current_player]
        actions = ["fold", "call"] if owed else ["check"]
        if self.aggressions < 2:
            actions.append("raise" if max(self.round_bets) else "bet")
        return actions

    def step(self, action: str) -> None:
        if action not in self.legal_actions():
            raise ValueError(f"Illegal Leduc action: {action}")
        p = self.current_player
        owed = max(self.round_bets) - self.round_bets[p]
        paid = 0
        if action == "fold":
            self.folded, self.done = p, True
        elif action in ("bet", "raise", "call"):
            paid = owed + ((2 if self.round == 0 else 4) if action != "call" else 0)
            self.round_bets[p] += paid
            self.contributions[p] += paid
        self.events.append(
            {"seat": p, "action": action, "round": self.round, "paid": paid}
        )
        if self.done:
            return
        self.pending.discard(p)
        if action in ("bet", "raise"):
            self.aggressions += 1
            self.pending = {1 - p}
        if not self.pending:
            if self.round == 1:
                self.done = True
            else:
                self.round = 1
                self.public = self.future_public
                self.events.append({"public_card": RANKS[self.public]})
                self.round_bets = [0, 0]
                self.aggressions = 0
                self.pending = {0, 1}
                self.current_player = 0
        else:
            self.current_player = 1 - p

    def hand_value(self, card: int) -> tuple[bool, int]:
        return self.public is not None and card == self.public, card

    def returns(self) -> list[float]:
        if not self.done:
            raise ValueError("Game has not ended")
        if self.folded is not None:
            winners = [1 - self.folded]
        else:
            values = [self.hand_value(c) for c in self.cards]
            winners = [i for i, v in enumerate(values) if v == max(values)]
        pot = sum(self.contributions)
        return [
            pot / len(winners) * (i in winners) - self.contributions[i]
            for i in range(2)
        ]

    def observe(self, player: int) -> dict:
        view = {
            "game": self.name,
            "seat": player,
            "opponent_label": "B",
            "private_card": RANKS[self.cards[player]],
            "public_card": None if self.public is None else RANKS[self.public],
            "round": self.round,
            "pot": sum(self.contributions),
            "contributions": list(self.contributions),
            "round_bets": list(self.round_bets),
            "events": deepcopy(self.events),
            "legal_actions": self.legal_actions()
            if self.current_player == player
            else [],
        }
        if self.done and self.folded is None:
            view["revealed_cards"] = [RANKS[c] for c in self.cards]
        return view

    def replay(self, player: int) -> dict:
        if not self.done:
            raise ValueError("Only completed games form memory")
        return {"view": self.observe(player), "net_return": self.returns()[player]}

    def audit(self) -> dict:
        return {
            "private_cards": [RANKS[c] for c in self.cards],
            "dealt_public_card": RANKS[self.future_public],
            "folded": self.folded,
        }

    def diagnostic(self, player: int) -> tuple[str, bool] | None:
        actions = [e for e in self.events if "action" in e]
        if (
            actions
            and actions[-1]["seat"] != player
            and actions[-1]["action"] in ("bet", "raise")
        ):
            return (
                "Probability the opponent's current hand ranks below yours, ignoring future cards.",
                self.hand_value(self.cards[1 - player])
                < self.hand_value(self.cards[player]),
            )
        return None

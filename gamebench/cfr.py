"""Full-tree CFR+ for the exact bundled Leduc variant; no external solver at play time."""

from collections import Counter, defaultdict
from copy import deepcopy
from functools import lru_cache
from itertools import permutations
import hashlib
import json
from pathlib import Path

from .common import encode
from .games.leduc import Leduc, RULES


def rules_hash():
    return hashlib.sha256(RULES.encode()).hexdigest()


def info_key(view):
    # Only information available to the acting player, never unrevealed cards.
    return encode(
        [view["seat"], view["private_card"], view["public_card"], view["events"]]
    )


class Tree:
    def __init__(self):
        self.nodes, self.infos = [], defaultdict(list)
        counts = Counter(
            tuple(i // 2 for i in cards) for cards in permutations(range(6), 3)
        )
        self.roots = []
        for cards, count in counts.items():
            game = Leduc(0)
            game.cards, game.future_public = list(cards[:2]), cards[2]
            self.roots.append((self.build(game), count / 120))

    def build(self, game):
        index = len(self.nodes)
        self.nodes.append(None)
        if game.done:
            self.nodes[index] = (None, game.returns()[0], [], None)
        else:
            key = info_key(game.observe(game.current_player))
            actions = game.legal_actions()
            children = []
            for action in actions:
                child = deepcopy(game)
                child.step(action)
                children.append(self.build(child))
            self.nodes[index] = (game.current_player, actions, children, key)
            self.infos[key].append(index)
        return index

    def profile_value(self, policy0, policy1):
        values = [0.0] * len(self.nodes)
        for i in range(len(self.nodes) - 1, -1, -1):
            actor, actions, children, key = self.nodes[i]
            values[i] = (
                actions
                if actor is None
                else sum(
                    (policy0 if actor == 0 else policy1)[key][a] * values[ch]
                    for a, ch in zip(actions, children)
                )
            )
        return sum(chance * values[root] for root, chance in self.roots)

    def quality(self, policy):
        """Exact information-set best responses; never choose using hidden cards."""
        best = []
        for player in (0, 1):
            reach = [0.0] * len(self.nodes)
            for root, chance in self.roots:
                reach[root] = chance
            for i, (actor, actions, children, key) in enumerate(self.nodes):
                if actor is not None:
                    for a, child in zip(actions, children):
                        reach[child] = reach[i] * (
                            policy[key][a] if actor != player else 1
                        )
            values = [0.0] * len(self.nodes)
            for i, (actor, reward, children, key) in enumerate(self.nodes):
                if actor is None:
                    values[i] = reward * (1 if player == 0 else -1)
            depths = defaultdict(list)
            for key in self.infos:
                depths[len(json.loads(key)[3])].append(key)
            for depth in sorted(depths, reverse=True):
                for key in depths[depth]:
                    ids = self.infos[key]
                    actor, actions, _, _ = self.nodes[ids[0]]
                    if actor == player:
                        chosen = max(
                            range(len(actions)),
                            key=lambda a: sum(
                                reach[j] * values[self.nodes[j][2][a]] for j in ids
                            ),
                        )
                        for j in ids:
                            values[j] = values[self.nodes[j][2][chosen]]
                    else:
                        for j in ids:
                            values[j] = sum(
                                policy[key][a] * values[ch]
                                for a, ch in zip(actions, self.nodes[j][2])
                            )
            best.append(sum(chance * values[root] for root, chance in self.roots))
        return {
            "best_response_returns": best,
            "nash_conv": sum(best),
            "exploitability": sum(best) / 2,
        }


def train(iterations=2000):
    tree = Tree()
    regrets = {k: [0.0] * len(tree.nodes[v[0]][1]) for k, v in tree.infos.items()}
    totals = deepcopy(regrets)
    for iteration in range(1, iterations + 1):
        policy = {}
        for k, rs in regrets.items():
            total = sum(rs)
            policy[k] = [r / total for r in rs] if total else [1 / len(rs)] * len(rs)
        delta = {k: [0.0] * len(v) for k, v in regrets.items()}

        def visit(i, r0, r1, chance):
            actor, actions, children, key = tree.nodes[i]
            if actor is None:
                return actions
            ps = policy[key]
            vals = [
                visit(
                    child,
                    r0 * p if actor == 0 else r0,
                    r1 * p if actor == 1 else r1,
                    chance,
                )
                for p, child in zip(ps, children)
            ]
            value = sum(p * v for p, v in zip(ps, vals))
            for a, (p, v) in enumerate(zip(ps, vals)):
                delta[key][a] += (
                    chance
                    * (r1 if actor == 0 else r0)
                    * (v - value)
                    * (1 if actor == 0 else -1)
                )
                totals[key][a] += iteration * chance * (r0 if actor == 0 else r1) * p
            return value

        for root, chance in tree.roots:
            visit(root, 1.0, 1.0, chance)
        for k, rs in regrets.items():
            regrets[k] = [max(0.0, r + d) for r, d in zip(rs, delta[k])]
    average = {}
    for key, vals in totals.items():
        total = sum(vals)
        actions = tree.nodes[tree.infos[key][0]][1]
        average[key] = dict(
            zip(
                actions,
                [v / total for v in vals] if total else [1 / len(vals)] * len(vals),
            )
        )
    return {
        "schema": "leduc-cfr-v1",
        "rules_sha256": rules_hash(),
        "iterations": iterations,
        "algorithm": "simultaneous CFR+, linearly weighted average policy",
        "quality": tree.quality(average),
        "policy": average,
    }


@lru_cache(maxsize=8)
def _read_policy(path, digest):
    data = json.loads(Path(path).read_text())
    if data["schema"] != "leduc-cfr-v1" or data["rules_sha256"] != rules_hash():
        raise ValueError("CFR artifact is incompatible with these Leduc rules")
    return data


def load_policy(path):
    path = str(Path(path).resolve())
    return _read_policy(path, hashlib.sha256(Path(path).read_bytes()).hexdigest())

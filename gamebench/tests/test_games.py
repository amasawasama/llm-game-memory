import random
import unittest
from gamebench.common import weighted_choice
from gamebench.games import make_game
from gamebench.games.leduc import Leduc
from gamebench.games.dice import LiarsDice
from gamebench.opponents import distribution, dice_truth


class GamesTest(unittest.TestCase):
    def test_known_leduc_hand_and_net_chips(self):
        game = Leduc(1)
        game.cards, game.future_public = [2, 1], 2
        for action in ["check", "bet", "call", "bet", "call"]:
            game.step(action)
        self.assertTrue(game.done)
        self.assertEqual(game.returns(), [7, -7])
        self.assertEqual(game.observe(0)["revealed_cards"], ["K", "Q"])

    def test_leduc_fold_does_not_reveal(self):
        game = Leduc(2)
        game.step("bet")
        game.step("fold")
        self.assertEqual(game.returns(), [1, -1])
        view = game.replay(0)["view"]
        self.assertNotIn("revealed_cards", view)
        self.assertIsNone(view["public_card"])
        self.assertNotIn("private_cards", view)

    def test_leduc_max_investment_and_tie(self):
        game = Leduc(1)
        game.cards, game.future_public = [2, 2], 0
        for action in ["bet", "raise", "call", "bet", "raise", "call"]:
            game.step(action)
        self.assertEqual(game.contributions, [13, 13])
        self.assertEqual(game.returns(), [0, 0])

    def test_dice_truth_wilds_and_payout(self):
        game = LiarsDice(1)
        game.dice = [[1, 3], [2, 3]]
        game.step("bid:3:1")
        game.step("challenge")
        self.assertTrue(game.last_truth())
        self.assertEqual(game.returns(), [1, -1])
        other = LiarsDice(1)
        other.dice = game.dice
        other.step("bid:3:3")
        other.step("challenge")
        self.assertFalse(other.last_truth())
        self.assertEqual(other.returns(), [-1, 1])

    def test_views_are_copies_and_never_contain_hidden_truth(self):
        for name in ["leduc", "liars_dice"]:
            game = make_game(name, 2)
            view = game.observe(0)
            self.assertNotIn("revealed_cards", view)
            self.assertNotIn("revealed_dice", view)
            view["events"].append({"injected": True})
            self.assertEqual(game.events, [])
        g = LiarsDice(1)
        self.assertNotIn("private_dice", g.observe(1)["events"])

    def test_dice_prior_exact_probability(self):
        view = LiarsDice(1).observe(0)
        view["private_dice"] = [1, 1]
        self.assertAlmostEqual(dice_truth(view, "bid:4:1"), 4 / 9)
        self.assertEqual(dice_truth(view, "bid:4:3"), 0)

    def test_many_stochastic_games_are_legal_finite_and_zero_sum(self):
        for name in ["leduc", "liars_dice"]:
            for seed in range(300):
                game = make_game(name, seed)
                rng = random.Random(seed)
                steps = 0
                while not game.done:
                    view = game.observe(game.current_player)
                    policy = distribution(view, {"bluff": 0.6, "support_target": 0.35})
                    self.assertEqual(set(policy), set(game.legal_actions()))
                    self.assertAlmostEqual(sum(policy.values()), 1)
                    game.step(weighted_choice(policy, rng))
                    steps += 1
                    self.assertLessEqual(steps, 13)
                self.assertEqual(sum(game.returns()), 0)

    def test_illegal_action_does_not_advance_state(self):
        for name in ["leduc", "liars_dice"]:
            game = make_game(name, 3)
            before = game.observe(0)
            with self.assertRaises(ValueError):
                game.step("not_an_action")
            self.assertEqual(before, game.observe(0))


if __name__ == "__main__":
    unittest.main()

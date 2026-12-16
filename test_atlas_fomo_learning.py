"""Forward paper fixtures; never contact a provider or wallet."""
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase

import atlas_fomo as radar
import atlas_fomo_learning as lab
from atlas_fomo_worker import Checkpoint
import bloodhunt_engine as paper
from test_atlas_fomo import NOW, MINUTE, pool, quote


class FomoLearningTests(TestCase):
    def observed(self, n=55, values=None, overlapping=False):
        state = lab.book({})
        for idx in range(n):
            opened = NOW + idx * timedelta(days=2)
            finish = opened + timedelta(days=1 if not overlapping else 80)
            state["rows"].append({"mint": str(idx), "cohort": "early pool", "opened": opened.isoformat(),
                                  "ready": finish.isoformat(), "returns": values or {
                                      "baseline": .01, "quick": .06, "longer": .025}})
        return state

    def test_requires_independent_temporal_evidence_for_every_cohort(self):
        later = NOW + timedelta(days=200)
        self.assertEqual(lab.choose(self.observed(n=44), "early pool", later)[0], "baseline")
        self.assertEqual(lab.choose(self.observed(overlapping=True), "early pool", later)[0], "baseline")
        self.assertEqual(lab.choose(self.observed(), "deeper pool", later)[0], "baseline")
        self.assertEqual(lab.choose(self.observed(), "early pool", later)[0], "quick")
        self.assertEqual(lab.choose(self.observed(), "early pool", NOW)[0], "baseline")

    def test_can_choose_longer_or_skip_without_learning_from_future(self):
        later = NOW + timedelta(days=200)
        data = self.observed(values={"baseline": .01, "quick": .015, "longer": .09})
        self.assertEqual(lab.choose(data, "early pool", later)[0], "longer")
        neg = self.observed(values={"baseline": -.03, "quick": -.04, "longer": -.05})
        self.assertEqual(lab.choose(neg, "early pool", later)[0], "skip")
        for r in data["rows"][-15:]:
            r["returns"] = {"baseline": .02, "quick": .07, "longer": -.15}
        self.assertEqual(lab.choose(data, "early pool", later)[0], "baseline")

    def test_matched_exits_use_costs_and_persist_even_with_wallet_off(self):
        state, candidate = paper.fresh(), pool()
        key = candidate["id"]
        radar.cycle(state, [candidate], [], adaptive=True, quotes=lambda _: {key: quote()}, clock=lambda: NOW)
        self.assertEqual(state["cash"], paper.START)
        self.assertEqual(state["history"], [])
        t = NOW + MINUTE
        radar.cycle(state, [], [], adaptive=True, quotes=lambda p: {p[0]["id"]: quote(t, price=.008)},
                    clock=lambda: t)
        self.assertEqual(state["cash"], paper.START)
        self.assertEqual(len(state["horizon_lab"]["rows"]), 1)
        values = state["horizon_lab"]["rows"][0]["returns"]
        self.assertAlmostEqual(values["baseline"], .8 * .995**2 * .98 / 1.02 - 1)
        self.assertEqual(len(set(values.values())), 1)
        with TemporaryDirectory() as root:
            store = Checkpoint({"ATLAS_FOMO_DATA_DIR": root}.get)
            store.load()
            self.assertTrue(store.save(0, state))
            self.assertEqual(Checkpoint({"ATLAS_FOMO_DATA_DIR": root}.get).load()[1]["horizon_lab"],
                             state["horizon_lab"])

    def test_coverage_gate_blocks_promotion(self):
        later = NOW + timedelta(days=200)
        data = self.observed(values={"baseline": .01, "quick": .015, "longer": .09})
        data["censored"] = {"early pool": 35}
        self.assertEqual(lab.choose(data, "early pool", later),
                         ("baseline", "Too many missed or impaired quote windows"))

    def test_gaps_are_censored_and_never_count_as_profit(self):
        state, candidate = paper.fresh(), pool()
        key = candidate["id"]
        radar.cycle(state, [candidate], [], adaptive=True, quotes=lambda _: {key: quote()}, clock=lambda: NOW)
        t = NOW + 4 * MINUTE
        radar.cycle(state, [], [], adaptive=True, quotes=lambda _: {key: quote(t, price=.025)}, clock=lambda: t)
        self.assertEqual(state["horizon_lab"]["gaps"], 1)
        self.assertEqual(state["horizon_lab"]["rows"], [])
        self.assertEqual(state["cash"], paper.START)

    def test_adaptive_entry_keeps_profile_and_size_even_when_learning_pauses(self):
        candidate, state = pool(), paper.fresh()
        now = NOW + timedelta(days=200)
        candidate["observed"] = now.isoformat()
        state["horizon_lab"] = self.observed(values={"baseline": .01, "quick": .012, "longer": .08})
        key = candidate["id"]
        radar.cycle(state, [candidate], [], armed=True, adaptive=True,
                    quotes=lambda _: {key: quote(now)}, clock=lambda: now)
        self.assertEqual(state["positions"][key]["profile"], "longer")
        self.assertEqual(state["positions"][key]["cost"], paper.ENTRY)
        t = now + MINUTE
        radar.cycle(state, [], [], quotes=lambda _: {key: quote(t, price=.015)}, clock=lambda: t)
        self.assertIn(key, state["positions"])
        t += MINUTE
        radar.cycle(state, [], [], quotes=lambda _: {key: quote(t, price=.013)}, clock=lambda: t)
        self.assertFalse(state["positions"])
        self.assertEqual(state["history"][-1]["reason"], "Trailing exit")

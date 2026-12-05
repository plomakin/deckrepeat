"""Spaced-repetition schedulers: FSRS-5 (default) and classic Anki SM-2.

Pure Python, deterministic. Cards are plain dicts with keys:
  id, state (0 new / 1 learning / 2 review / 3 relearning), due (unix secs),
  ivl (days), ease (permille), reps, lapses, step, stability, difficulty,
  last_review (unix secs or 0)
"""

from __future__ import annotations

import math
import random
import time

NEW, LEARNING, REVIEW, RELEARNING = 0, 1, 2, 3
AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4
STATE_NAMES = {NEW: "new", LEARNING: "learning", REVIEW: "review", RELEARNING: "relearning"}

# FSRS-5 default parameters (fsrs-rs / py-fsrs 5.x)
FSRS5_DEFAULT_W = [
    0.40255, 1.18385, 3.173, 15.69105, 7.1949, 0.5345, 1.4604, 0.0046,
    1.54575, 0.1192, 1.01925, 1.9395, 0.11, 0.29605, 2.2698, 0.2315,
    2.9898, 0.51655, 0.6621,
]
DECAY = -0.5
FACTOR = 0.9 ** (1.0 / DECAY) - 1.0  # = 19/81

DEFAULT_CONFIG = {
    "scheduler": "fsrs",          # fsrs | sm2
    "desired_retention": 0.9,
    "maximum_interval": 36500,
    "learn_steps": [1.0, 10.0],   # minutes
    "relearn_steps": [10.0],      # minutes
    "graduating_interval": 1,
    "easy_interval": 4,
    "starting_ease": 2500,
    "easy_bonus": 1.3,
    "hard_multiplier": 1.2,
    "interval_modifier": 1.0,
    "lapse_multiplier": 0.0,
    "minimum_lapse_interval": 1,
    "fuzz": True,
    "rollover_hour": 4,
    "utc_offset": None,           # seconds east of UTC; None = local time
    "fsrs_weights": None,
}


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


class DayClock:
    """Maps unix timestamps to Anki-style 'days' with a rollover hour."""

    def __init__(self, rollover_hour: int = 4, utc_offset=None):
        self.rollover = int(rollover_hour)
        self.utc_offset = utc_offset

    def _offset(self, ts: float) -> int:
        if self.utc_offset is not None:
            return int(self.utc_offset)
        return int(time.localtime(ts).tm_gmtoff or 0)

    def day(self, ts: float) -> int:
        return int(math.floor((ts + self._offset(ts) - self.rollover * 3600) / 86400.0))

    def day_start(self, day: int) -> int:
        approx = day * 86400 + self.rollover * 3600
        return int(approx - self._offset(approx))


def format_interval(seconds: float) -> str:
    seconds = max(0, seconds)
    minutes = seconds / 60.0
    if minutes < 1:
        return "<1m"
    if minutes < 60:
        return "%dm" % round_half_up(minutes)
    hours = minutes / 60.0
    if hours < 24:
        return "%dh" % round_half_up(hours)
    days = hours / 24.0
    if days < 30:
        return "%dd" % round_half_up(days)
    if days < 365:
        return ("%.1fmo" % (days / 30.0)).replace(".0mo", "mo")
    return ("%.1fy" % (days / 365.0)).replace(".0y", "y")


# ----------------------------------------------------------------- FSRS math

class FSRS:
    def __init__(self, w=None, desired_retention: float = 0.9, maximum_interval: int = 36500):
        self.w = list(w or FSRS5_DEFAULT_W)
        self.desired_retention = float(desired_retention)
        self.maximum_interval = int(maximum_interval)

    def retrievability(self, elapsed_days: float, stability: float) -> float:
        if stability <= 0:
            return 0.0
        return (1.0 + FACTOR * max(0.0, elapsed_days) / stability) ** DECAY

    def init_stability(self, rating: int) -> float:
        return max(self.w[rating - 1], 0.1)

    def init_difficulty(self, rating: int) -> float:
        return clamp(self.w[4] - math.exp(self.w[5] * (rating - 1)) + 1.0, 1.0, 10.0)

    def _raw_init_difficulty(self, rating: int) -> float:
        return self.w[4] - math.exp(self.w[5] * (rating - 1)) + 1.0

    def next_difficulty(self, d: float, rating: int) -> float:
        delta = -self.w[6] * (rating - 3)
        d_prime = d + delta * (10.0 - d) / 9.0  # linear damping
        reverted = self.w[7] * self._raw_init_difficulty(EASY) + (1.0 - self.w[7]) * d_prime
        return clamp(reverted, 1.0, 10.0)

    def recall_stability(self, d: float, s: float, r: float, rating: int) -> float:
        hard_penalty = self.w[15] if rating == HARD else 1.0
        easy_bonus = self.w[16] if rating == EASY else 1.0
        inc = (math.exp(self.w[8]) * (11.0 - d) * s ** (-self.w[9])
               * (math.exp((1.0 - r) * self.w[10]) - 1.0) * hard_penalty * easy_bonus)
        return s * (inc + 1.0)

    def forget_stability(self, d: float, s: float, r: float) -> float:
        new_s = (self.w[11] * d ** (-self.w[12]) * ((s + 1.0) ** self.w[13] - 1.0)
                 * math.exp((1.0 - r) * self.w[14]))
        new_s_min = s / math.exp(self.w[17] * self.w[18])
        return max(0.1, min(new_s, new_s_min))

    def short_term_stability(self, s: float, rating: int) -> float:
        return max(0.1, s * math.exp(self.w[17] * (rating - 3 + self.w[18])))

    def next_interval(self, stability: float) -> int:
        raw = stability / FACTOR * (self.desired_retention ** (1.0 / DECAY) - 1.0)
        return int(clamp(round_half_up(raw), 1, self.maximum_interval))

    def next_memory(self, s, d, elapsed_days, rating, state):
        """Return (stability, difficulty) after a review."""
        if state == NEW or not s or not d:
            return self.init_stability(rating), self.init_difficulty(rating)
        if elapsed_days <= 0:
            return self.short_term_stability(s, rating), self.next_difficulty(d, rating)
        r = self.retrievability(elapsed_days, s)
        if rating == AGAIN:
            new_s = self.forget_stability(d, s, r)
        else:
            new_s = self.recall_stability(d, s, r, rating)
        return new_s, self.next_difficulty(d, rating)


def apply_fuzz(ivl: int, seed: int, max_ivl: int) -> int:
    if ivl < 3:
        return ivl
    delta = 1.0
    for start, end, factor in ((2.5, 7.0, 0.15), (7.0, 20.0, 0.1), (20.0, float("inf"), 0.05)):
        delta += factor * max(min(ivl, end) - start, 0.0)
    lo = max(2, round_half_up(ivl - delta))
    hi = min(round_half_up(ivl + delta), max_ivl)
    if hi < lo:
        return ivl
    return random.Random(seed).randint(lo, hi)


# ------------------------------------------------------------------ Scheduler

class Scheduler:
    def __init__(self, config: dict | None = None):
        cfg = dict(DEFAULT_CONFIG)
        cfg.update({k: v for k, v in (config or {}).items() if v is not None or k == "utc_offset"})
        self.cfg = cfg
        self.clock = DayClock(cfg["rollover_hour"], cfg["utc_offset"])
        self.fsrs = FSRS(cfg.get("fsrs_weights"), cfg["desired_retention"], cfg["maximum_interval"])
        self.learn_steps = [float(x) for x in cfg["learn_steps"]]
        self.relearn_steps = [float(x) for x in cfg["relearn_steps"]]

    @property
    def kind(self) -> str:
        return "sm2" if str(self.cfg.get("scheduler")) == "sm2" else "fsrs"

    # -- helpers
    def _fuzz(self, card, ivl: int) -> int:
        if not self.cfg.get("fuzz"):
            return ivl
        seed = int(card.get("id") or 0) * 7919 + int(card.get("reps") or 0)
        return apply_fuzz(ivl, seed, int(self.cfg["maximum_interval"]))

    def _steps_for(self, state):
        return self.relearn_steps if state == RELEARNING else self.learn_steps

    @staticmethod
    def _step_delay(steps, step: int, rating: int):
        """Return (delay_minutes, new_step) or None to graduate."""
        if not steps:
            return None
        step = clamp(step, 0, len(steps) - 1)
        if rating == AGAIN:
            return steps[0], 0
        if rating == HARD:
            if step == 0:
                if len(steps) == 1:
                    return min(steps[0] * 1.5, steps[0] + 1440.0), 0
                return (steps[0] + steps[1]) / 2.0, 0
            return steps[step], step
        if rating == GOOD:
            if step + 1 < len(steps):
                return steps[step + 1], step + 1
            return None
        return None  # EASY graduates

    def elapsed_days(self, card, now) -> int:
        last = card.get("last_review") or 0
        if not last:
            return 0
        return max(0, self.clock.day(now) - self.clock.day(last))

    # -- core
    def review(self, card: dict, rating: int, now: float | None = None) -> dict:
        """Return a new card dict after answering with rating (1..4)."""
        if rating not in (AGAIN, HARD, GOOD, EASY):
            raise ValueError("rating must be 1..4")
        now = float(time.time() if now is None else now)
        if self.kind == "sm2":
            out = self._review_sm2(dict(card), rating, now)
        else:
            out = self._review_fsrs(dict(card), rating, now)
        out["reps"] = int(card.get("reps") or 0) + 1
        out["last_review"] = int(now)
        return out

    def _schedule_days(self, card, ivl: int, now: float) -> dict:
        today = self.clock.day(now)
        card["ivl"] = int(ivl)
        card["due"] = self.clock.day_start(today + int(ivl))
        card["state"] = REVIEW
        card["step"] = 0
        return card

    def _schedule_minutes(self, card, minutes: float, step: int, state: int, now: float) -> dict:
        card["due"] = int(now + minutes * 60.0)
        card["step"] = int(step)
        card["state"] = state
        return card

    # FSRS
    def _fsrs_review_intervals(self, s_by_rating) -> dict:
        hard = self.fsrs.next_interval(s_by_rating[HARD])
        good = self.fsrs.next_interval(s_by_rating[GOOD])
        easy = self.fsrs.next_interval(s_by_rating[EASY])
        hard = min(hard, good)
        good = max(good, hard + 1)
        easy = max(easy, good + 1)
        return {HARD: hard, GOOD: good, EASY: easy}

    def _review_fsrs(self, card, rating, now):
        state = int(card.get("state") or 0)
        elapsed = self.elapsed_days(card, now)
        s = float(card.get("stability") or 0.0)
        d = float(card.get("difficulty") or 0.0)
        if state != NEW and (s <= 0 or d <= 0):
            # memory state missing (e.g. imported SM-2 card): estimate it
            s, d = self._estimate_memory(card)
        new_s, new_d = self.fsrs.next_memory(s, d, elapsed, rating, state)
        card["stability"] = round(new_s, 6)
        card["difficulty"] = round(new_d, 6)

        if state == REVIEW:
            if rating == AGAIN:
                card["lapses"] = int(card.get("lapses") or 0) + 1
                if self.relearn_steps:
                    return self._schedule_minutes(card, self.relearn_steps[0], 0, RELEARNING, now)
                ivl = min(self.fsrs.next_interval(new_s), max(1, int(card.get("ivl") or 1)))
                return self._schedule_days(card, ivl, now)
            s_all = {r: self.fsrs.next_memory(s, d, elapsed, r, state)[0] for r in (HARD, GOOD, EASY)}
            ivl = self._fsrs_review_intervals(s_all)[rating]
            return self._schedule_days(card, self._fuzz(card, ivl), now)

        # NEW / LEARNING / RELEARNING
        steps_state = RELEARNING if state == RELEARNING else LEARNING
        steps = self._steps_for(steps_state)
        step = 0 if state == NEW else int(card.get("step") or 0)
        res = self._step_delay(steps, step, rating)
        if res is not None:
            minutes, new_step = res
            if minutes >= 1440.0:
                return self._schedule_days(card, self.fsrs.next_interval(new_s), now)
            return self._schedule_minutes(card, minutes, new_step, steps_state, now)
        ivl = self.fsrs.next_interval(new_s)
        if rating == EASY:
            good_res = self._step_delay(steps, step, GOOD)
            if good_res is None:
                good_s = self.fsrs.next_memory(s, d, elapsed, GOOD, state)[0]
                ivl = max(ivl, self.fsrs.next_interval(good_s) + 1)
        return self._schedule_days(card, self._fuzz(card, ivl), now)

    def _estimate_memory(self, card):
        ivl = max(1, int(card.get("ivl") or 1))
        ease = int(card.get("ease") or 2500) / 1000.0
        s = float(ivl)
        d = clamp(11.0 - (ease - 1.0) * 3.0, 1.0, 10.0)  # 2.5 -> 6.5, 1.3 -> 10
        return s, d

    # SM-2
    def _review_sm2(self, card, rating, now):
        cfg = self.cfg
        state = int(card.get("state") or 0)
        ease = int(card.get("ease") or 0) or int(cfg["starting_ease"])
        card["ease"] = ease
        max_ivl = int(cfg["maximum_interval"])
        if state == REVIEW:
            ivl = max(1, int(card.get("ivl") or 1))
            elapsed = self.elapsed_days(card, now)
            late = max(0, elapsed - ivl)
            if rating == AGAIN:
                card["lapses"] = int(card.get("lapses") or 0) + 1
                card["ease"] = max(1300, ease - 200)
                lapse_ivl = max(int(cfg["minimum_lapse_interval"]),
                                round_half_up(ivl * float(cfg["lapse_multiplier"])))
                card["ivl"] = lapse_ivl
                if self.relearn_steps:
                    return self._schedule_minutes(card, self.relearn_steps[0], 0, RELEARNING, now)
                return self._schedule_days(card, lapse_ivl, now)
            ivls = self._sm2_intervals(ivl, late, ease)
            if rating == HARD:
                card["ease"] = max(1300, ease - 150)
            elif rating == EASY:
                card["ease"] = ease + 150
            new_ivl = min(ivls[rating], max_ivl)
            return self._schedule_days(card, self._fuzz(card, new_ivl), now)

        steps_state = RELEARNING if state == RELEARNING else LEARNING
        steps = self._steps_for(steps_state)
        step = 0 if state == NEW else int(card.get("step") or 0)
        res = self._step_delay(steps, step, rating)
        if res is not None:
            minutes, new_step = res
            return self._schedule_minutes(card, minutes, new_step, steps_state, now)
        if state == RELEARNING:
            base = max(1, int(card.get("ivl") or 1))
            ivl = base + 1 if rating == EASY else base
        else:
            ivl = int(cfg["easy_interval"]) if rating == EASY else int(cfg["graduating_interval"])
        return self._schedule_days(card, min(ivl, max_ivl), now)

    def _sm2_intervals(self, ivl: int, late: int, ease_permille: int) -> dict:
        cfg = self.cfg
        ease = ease_permille / 1000.0
        mod = float(cfg["interval_modifier"])
        hard_mult = float(cfg["hard_multiplier"])
        hard = max(round_half_up(ivl * hard_mult * mod), ivl + 1)
        good = max(round_half_up((ivl + late / 2.0) * ease * mod), hard + 1)
        easy = max(round_half_up((ivl + late) * ease * float(cfg["easy_bonus"]) * mod), good + 1)
        return {HARD: hard, GOOD: good, EASY: easy}

    # -- previews
    def preview(self, card: dict, now: float | None = None) -> dict:
        """Return {rating: {'seconds': n, 'label': '10m'}} for the four buttons."""
        now = float(time.time() if now is None else now)
        out = {}
        saved_fuzz = self.cfg.get("fuzz")
        self.cfg["fuzz"] = False
        try:
            for r in (AGAIN, HARD, GOOD, EASY):
                nc = self.review(card, r, now)
                if nc["state"] == REVIEW:
                    secs = int(nc["ivl"]) * 86400
                else:
                    secs = max(0, nc["due"] - now)
                out[r] = {"seconds": int(secs), "label": format_interval(secs)}
        finally:
            self.cfg["fuzz"] = saved_fuzz
        return out

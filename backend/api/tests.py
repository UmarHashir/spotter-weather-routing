"""Unit tests for every threshold boundary, load rule, and ranking step
in the assessment brief. Run: python manage.py test"""
from django.test import SimpleTestCase

from .risk import (
    Risk, checkpoint_risk, checkpoint_spacing_miles, rain_risk, rank_routes,
    snow_risk, summarize_route, wind_risk,
)


class WindThresholdTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (0, Risk.LOW), (24.9, Risk.LOW),
            (25, Risk.MODERATE), (34.9, Risk.MODERATE),
            (35, Risk.HIGH), (44.9, Risk.HIGH),
            (45, Risk.SEVERE), (54.9, Risk.SEVERE),
            (55, Risk.NO_TRAVEL), (80, Risk.NO_TRAVEL),
        ]
        for mph, expected in cases:
            with self.subTest(mph=mph):
                self.assertEqual(wind_risk(mph), expected)


class RainThresholdTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (0, Risk.LOW), (0.09, Risk.LOW),
            (0.10, Risk.MODERATE), (0.24, Risk.MODERATE),
            (0.25, Risk.HIGH), (0.49, Risk.HIGH),
            (0.50, Risk.SEVERE), (1.00, Risk.SEVERE),  # exactly 1.00 = Severe
            (1.01, Risk.NO_TRAVEL),
        ]
        for rate, expected in cases:
            with self.subTest(rate=rate):
                self.assertEqual(rain_risk(rate), expected)


class SnowThresholdTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (0, Risk.LOW), (0.49, Risk.LOW),
            (0.5, Risk.MODERATE), (0.99, Risk.MODERATE),
            (1.0, Risk.HIGH), (1.99, Risk.HIGH),
            (2.0, Risk.SEVERE), (3.0, Risk.SEVERE),  # exactly 3.0 = Severe
            (3.01, Risk.NO_TRAVEL),
        ]
        for rate, expected in cases:
            with self.subTest(rate=rate):
                self.assertEqual(snow_risk(rate), expected)


class LoadRuleTests(SimpleTestCase):
    def test_55mph_no_travel_any_load(self):
        self.assertEqual(checkpoint_risk(55, 0, 0, 0), Risk.NO_TRAVEL)
        self.assertEqual(checkpoint_risk(60, 0, 0, 45_000), Risk.NO_TRAVEL)

    def test_45_to_54_heavy_load_no_travel(self):
        self.assertEqual(checkpoint_risk(45, 0, 0, 30_001), Risk.NO_TRAVEL)
        self.assertEqual(checkpoint_risk(54.9, 0, 0, 35_000), Risk.NO_TRAVEL)
        # Exactly 30,000 lb is NOT "> 30,000" -> stays Severe.
        self.assertEqual(checkpoint_risk(45, 0, 0, 30_000), Risk.SEVERE)
        self.assertEqual(checkpoint_risk(50, 0, 0, 10_000), Risk.SEVERE)

    def test_35_to_44_very_heavy_load_severe(self):
        self.assertEqual(checkpoint_risk(35, 0, 0, 40_001), Risk.SEVERE)
        self.assertEqual(checkpoint_risk(44.9, 0, 0, 45_000), Risk.SEVERE)
        # Exactly 40,000 lb is NOT "> 40,000" -> stays High.
        self.assertEqual(checkpoint_risk(40, 0, 0, 40_000), Risk.HIGH)
        self.assertEqual(checkpoint_risk(40, 0, 0, 35_000), Risk.HIGH)

    def test_load_rules_never_downgrade(self):
        # Rain already No Travel; light load must not soften it.
        self.assertEqual(checkpoint_risk(40, 1.5, 0, 45_000), Risk.NO_TRAVEL)
        self.assertEqual(checkpoint_risk(10, 0, 3.5, 0), Risk.NO_TRAVEL)

    def test_worst_hazard_wins(self):
        self.assertEqual(checkpoint_risk(10, 0.3, 0, 0), Risk.HIGH)       # rain
        self.assertEqual(checkpoint_risk(10, 0, 0.7, 0), Risk.MODERATE)   # snow
        self.assertEqual(checkpoint_risk(30, 0.05, 0.1, 0), Risk.MODERATE)  # wind
        self.assertEqual(checkpoint_risk(5, 0.01, 0, 35_000), Risk.LOW)


class SpacingTests(SimpleTestCase):
    def test_spacing_by_length(self):
        self.assertEqual(checkpoint_spacing_miles(50), 10)
        self.assertEqual(checkpoint_spacing_miles(150), 10)
        self.assertEqual(checkpoint_spacing_miles(151), 25)
        self.assertEqual(checkpoint_spacing_miles(600), 25)
        self.assertEqual(checkpoint_spacing_miles(601), 50)
        self.assertEqual(checkpoint_spacing_miles(2500), 50)


class SummaryTests(SimpleTestCase):
    def test_miles_and_average(self):
        checkpoints = [{"risk_level": int(r)} for r in
                       (Risk.LOW, Risk.HIGH, Risk.SEVERE, Risk.NO_TRAVEL)]
        summary = summarize_route(checkpoints, spacing_mi=25, duration_min=300)
        self.assertEqual(summary["high_mi"], 25)
        self.assertEqual(summary["severe_mi"], 25)
        self.assertEqual(summary["no_travel_mi"], 25)
        self.assertEqual(summary["avg_risk"], (0 + 2 + 3 + 4) / 4)


def summary(no_travel=0, severe=0, high=0, avg=0.0, duration=300):
    return {"no_travel_mi": no_travel, "severe_mi": severe, "high_mi": high,
            "avg_risk": avg, "duration_min": duration}


class RankingTests(SimpleTestCase):
    def test_no_travel_miles_rank_first(self):
        # Route 0 has fewer Severe miles but some No-Travel -> route 1 wins.
        routes = [summary(no_travel=25, severe=0), summary(no_travel=0, severe=100)]
        self.assertEqual(rank_routes(routes), [1, 0])

    def test_severe_then_high(self):
        routes = [summary(severe=50, high=0), summary(severe=25, high=200)]
        self.assertEqual(rank_routes(routes), [1, 0])
        routes = [summary(severe=25, high=50), summary(severe=25, high=25)]
        self.assertEqual(rank_routes(routes), [1, 0])

    def test_avg_risk_then_duration(self):
        routes = [summary(avg=1.5, duration=200), summary(avg=1.0, duration=400)]
        self.assertEqual(rank_routes(routes), [1, 0])
        routes = [summary(avg=1.0, duration=400), summary(avg=1.0, duration=200)]
        self.assertEqual(rank_routes(routes), [1, 0])

    def test_full_order(self):
        routes = [
            summary(severe=75, high=25, avg=2.0, duration=240),   # worst
            summary(severe=0, high=50, avg=1.0, duration=300),    # best
            summary(severe=25, high=0, avg=0.5, duration=200),    # middle
        ]
        self.assertEqual(rank_routes(routes), [1, 2, 0])

"""Pruebas del escenario simulado de semestre (campus_scenario.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from campus_scenario import BUILDINGS, simulate  # noqa: E402


def test_scenario_is_reproducible_and_marked_synthetic():
    a, b = simulate(seed=7), simulate(seed=7)
    assert a.equals(b)
    assert a['isSynthetic'].all()
    assert set(a['buildingId']) == set(BUILDINGS)


def test_onboarding_weeks_are_busier_than_mid_semester():
    df = simulate(seed=7)
    weekdays = df[df['date'].dt.weekday < 5]
    first = weekdays[(weekdays['date'] >= '2026-08-31') & (weekdays['date'] < '2026-09-07')]['viewCount'].mean()
    mid = weekdays[(weekdays['date'] >= '2026-10-19') & (weekdays['date'] < '2026-10-26')]['viewCount'].mean()
    assert first > 1.5 * mid


def test_weekends_are_quieter_than_weekdays():
    df = simulate(seed=7)
    weekend = df[df['date'].dt.weekday >= 5]['viewCount'].mean()
    weekday = df[df['date'].dt.weekday < 5]['viewCount'].mean()
    assert weekend < 0.5 * weekday


def test_model_beats_persistence_for_demand_in_semester_scenario():
    from campus_scenario import evaluate
    r = evaluate(simulate(seed=42))['mobility_demand']
    assert r['modelo']['macro_f1'] > r['linea_base']['macro_f1'] + 0.1

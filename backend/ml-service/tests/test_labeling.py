"""Pruebas del etiquetado v3 (labeling.py): objetivo del día siguiente, sin fuga de información."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from labeling import (  # noqa: E402
    DEMAND_LABELS, FEATURES, add_features, add_history_and_target, build_datasets,
    demand_level, fit_thresholds, persistence_baseline, prepare_daily, temporal_split,
)


def make_records(days=60, buildings=('A', 'B'), base=None, seed=0):
    """Registros diarios con patrón semanal; el edificio B tiene 5 veces más tráfico que A."""
    rng = np.random.default_rng(seed)
    base = base or {'A': 40, 'B': 200}
    start = pd.Timestamp('2026-01-05')  # lunes
    rows = []
    for b in buildings:
        for d in range(days):
            date = start + pd.Timedelta(days=d)
            weekend = date.weekday() >= 5
            views = base[b] * (0.4 if weekend else 1.0) * rng.uniform(0.8, 1.2)
            rows.append({
                'buildingId': b, 'date': date, 'viewCount': round(views),
                'uniqueVisitors': round(views * 0.6), 'peakVisits': round(views * 0.2),
                'averageViewDuration': 120.0, 'eventsCount': int(d % 10 == 0),
            })
    return pd.DataFrame(rows)


def test_target_is_next_day_value():
    daily = add_history_and_target(prepare_daily(make_records(days=10, buildings=('A',))))
    for i in range(len(daily) - 1):
        assert daily.loc[i, 'targetViews'] == daily.loc[i + 1, 'viewCount']
        assert daily.loc[i, 'targetDayOfWeek'] == daily.loc[i + 1, 'date'].weekday()
    assert pd.isna(daily.loc[len(daily) - 1, 'targetViews'])


def test_duplicate_records_of_same_day_are_merged():
    rec = make_records(days=3, buildings=('A',))
    doubled = pd.concat([rec, rec])
    daily = prepare_daily(doubled)
    assert len(daily) == 3
    assert daily['viewCount'].tolist() == (rec['viewCount'] * 2).tolist()


def test_temporal_split_has_no_overlap():
    train, test, th, cutoff = build_datasets(make_records())
    assert train['date'].max() < cutoff <= test['date'].min()
    # Ningún objetivo del entrenamiento cae en el periodo de prueba.
    assert train['targetDate'].max() < cutoff


def test_thresholds_come_only_from_training_period():
    rec = make_records(days=60)
    daily = add_history_and_target(prepare_daily(rec))
    train, test, cutoff = temporal_split(daily)
    th_before = fit_thresholds(train)
    # Inflar el periodo de prueba no debe mover los umbrales.
    inflated = daily.copy()
    inflated.loc[inflated['date'] >= cutoff, 'viewCount'] *= 100
    train2, _, _ = temporal_split(inflated)
    assert fit_thresholds(train2).demand == th_before.demand


def test_thresholds_are_relative_to_each_building():
    _, _, th, _ = build_datasets(make_records())
    # 120 vistas es "Alta" para el edificio tranquilo y "Baja" para el concurrido.
    assert demand_level('A', 120, th) == 'Alta'
    assert demand_level('B', 120, th) == 'Baja'


def test_label_is_not_a_function_of_same_day_inputs():
    """Dos días con las mismas entradas pueden tener etiquetas distintas: depende de mañana."""
    rec = make_records(days=40, buildings=('A',))
    daily = add_history_and_target(prepare_daily(rec))
    th = fit_thresholds(daily)
    i, j = 3, 10
    daily.loc[j, ['viewCount', 'uniqueVisitors', 'peakVisits']] = daily.loc[i, ['viewCount', 'uniqueVisitors', 'peakVisits']].values
    daily.loc[i, 'targetViews'] = th.demand['A'][0] - 1   # mañana tranquila
    daily.loc[j, 'targetViews'] = th.demand['A'][1] + 1   # mañana concurrida
    from labeling import add_labels
    labeled = add_labels(add_features(daily, th), th)
    assert labeled.loc[i, 'mobility_demand'] == 'Baja'
    assert labeled.loc[j, 'mobility_demand'] == 'Alta'


def test_features_exclude_target_columns():
    for forbidden in ('targetViews', 'targetPeakVisits', 'mobility_demand', 'saturationLevel'):
        assert forbidden not in FEATURES


def test_relative_features_are_comparable_between_buildings():
    train, _, th, _ = build_datasets(make_records())
    means = train.groupby('buildingId')['viewsRel'].mean()
    assert means['A'] == pytest.approx(means['B'], rel=0.25)


def test_persistence_baseline_returns_one_prediction_per_row():
    _, test, th, _ = build_datasets(make_records())
    demand, saturation = persistence_baseline(test, th)
    assert len(demand) == len(test) == len(saturation)
    assert set(demand) <= set(DEMAND_LABELS)


def test_model_beats_persistence_on_weekly_pattern():
    """Con un patrón semanal claro, el modelo debe superar a "mañana igual que hoy"."""
    from sklearn.ensemble import RandomForestClassifier
    from labeling import classification_metrics
    train, test, th, _ = build_datasets(make_records(days=120, seed=1))
    model = RandomForestClassifier(n_estimators=100, random_state=0, class_weight='balanced')
    model.fit(train[FEATURES], train['mobility_demand'])
    model_f1 = classification_metrics(test['mobility_demand'], model.predict(test[FEATURES]))['macro_f1']
    base_f1 = classification_metrics(test['mobility_demand'], persistence_baseline(test, th)[0])['macro_f1']
    assert model_f1 > base_f1

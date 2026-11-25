# campus_scenario.py
"""
Escenario simulado de un semestre en el campus, independiente de generateFakeBigData.js.

Sirve para observar cómo se comportan los modelos de día siguiente (labeling.py) cuando los datos
tienen la estructura que se espera en el ITA. NO son datos reales: cada registro sale con
isSynthetic=True y el escenario se describe con supuestos explícitos.

Supuestos (todos ajustables en SCENARIO):
  - Inicio de clases el 31 de agosto de 2026. Las tres primeras semanas, los alumnos de nuevo
    ingreso buscan edificios con más frecuencia: la demanda arranca en x2.2 y decae a x1.0.
  - Entre semana hay clases (lunes un poco más, viernes un poco menos); sábado x0.35, domingo x0.15.
  - Días inhábiles: 16 de septiembre, 2 y 16 de noviembre (x0.2).
  - Semanas de parciales (6, 11 y 16 del semestre): x1.15.
  - Eventos programados al azar (en promedio uno cada 2.5 semanas por edificio): x1.35 el día del
    evento y x1.10 el día anterior, cuando la gente consulta cómo llegar.
  - Cada edificio tiene su propio nivel de afluencia (alto, medio o bajo), asignado al azar con la
    semilla; no corresponde a la función real de cada edificio.
  - Ruido con inercia de un día a otro (AR(1) en escala logarítmica, phi = 0.5, sigma = 0.12).

Uso:
    python campus_scenario.py            # genera el escenario y evalúa los modelos contra la línea base
"""

from __future__ import annotations

import numpy as np
import pandas as pd

BUILDINGS = ['E-12', 'E-13', 'E-14', 'E-16', 'E-18', 'E-19', 'E-20',
             'E-21', 'E-23', 'E-25', 'E-26', 'E-27', 'E-27-B']

SCENARIO = {
    'start': '2026-08-17',
    'end': '2026-12-18',
    'classes_start': '2026-08-31',
    'onboarding_weeks': 3,
    'onboarding_peak': 2.2,
    'weekday_factor': {0: 1.05, 1: 1.0, 2: 1.0, 3: 0.97, 4: 0.85, 5: 0.35, 6: 0.15},
    'holidays': ['2026-09-16', '2026-11-02', '2026-11-16'],
    'holiday_factor': 0.2,
    'exam_weeks': [6, 11, 16],
    'exam_factor': 1.15,
    'events_per_week': 0.4,
    'event_factor': 1.35,
    'eve_factor': 1.10,
    'base_levels': {'alta': 260, 'media': 140, 'baja': 60},
    'ar_phi': 0.5,
    'ar_sigma': 0.12,
}


def onboarding_factor(day: pd.Timestamp, cfg=SCENARIO) -> float:
    """Repunte de búsquedas de alumnos de nuevo ingreso: decae linealmente en las primeras semanas."""
    start = pd.Timestamp(cfg['classes_start'])
    days = (day - start).days
    span = cfg['onboarding_weeks'] * 7
    if days < 0 or days >= span:
        return 1.0
    return cfg['onboarding_peak'] - (cfg['onboarding_peak'] - 1.0) * days / span


def semester_week(day: pd.Timestamp, cfg=SCENARIO) -> int:
    return (day - pd.Timestamp(cfg['classes_start'])).days // 7 + 1


def simulate(seed: int = 42, cfg=SCENARIO) -> pd.DataFrame:
    """Registros diarios por edificio con las columnas que espera labeling.prepare_daily."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(cfg['start'], cfg['end'], freq='D')
    holidays = {pd.Timestamp(h) for h in cfg['holidays']}
    levels = list(cfg['base_levels'])
    rows = []
    for building in BUILDINGS:
        base = cfg['base_levels'][levels[rng.integers(len(levels))]] * rng.uniform(0.85, 1.15)
        n_events = rng.poisson(cfg['events_per_week'] * len(days) / 7)
        event_days = set(rng.choice(days, size=min(n_events, len(days)), replace=False))
        noise = 0.0
        for day in days:
            factor = onboarding_factor(day, cfg) * cfg['weekday_factor'][day.weekday()]
            if day in holidays:
                factor *= cfg['holiday_factor']
            if 1 <= semester_week(day, cfg) and semester_week(day, cfg) in cfg['exam_weeks'] and day.weekday() < 5:
                factor *= cfg['exam_factor']
            has_event = day in event_days
            if has_event:
                factor *= cfg['event_factor']
            if (day + pd.Timedelta(days=1)) in event_days:
                factor *= cfg['eve_factor']
            noise = cfg['ar_phi'] * noise + rng.normal(0, cfg['ar_sigma'])
            views = max(0, round(base * factor * np.exp(noise)))
            rows.append({
                'buildingId': building,
                'date': day,
                'viewCount': views,
                'uniqueVisitors': round(views * rng.uniform(0.55, 0.75)),
                'peakVisits': round(views * rng.uniform(0.14, 0.22)),
                'averageViewDuration': float(rng.normal(140 + 40 * (onboarding_factor(day, cfg) - 1), 20)),
                'eventsCount': int(has_event),
                'isSynthetic': True,
            })
    return pd.DataFrame(rows)


def evaluate(records: pd.DataFrame) -> dict:
    """Entrena los clasificadores de día siguiente y los compara contra la persistencia."""
    from sklearn.ensemble import RandomForestClassifier
    from labeling import FEATURES, build_datasets, classification_metrics, persistence_baseline

    train, test, th, cutoff = build_datasets(records)
    base_demand, base_saturation = persistence_baseline(test, th)
    results = {'cutoff': str(cutoff)[:10], 'n_train': len(train), 'n_test': len(test)}
    for target, baseline in (('mobility_demand', base_demand), ('saturationLevel', base_saturation)):
        model = RandomForestClassifier(n_estimators=200, max_depth=10, min_samples_leaf=3,
                                       class_weight='balanced', random_state=42, n_jobs=-1)
        model.fit(train[FEATURES], train[target])
        results[target] = {
            'modelo': classification_metrics(test[target], model.predict(test[FEATURES])),
            'linea_base': classification_metrics(test[target], baseline),
        }
    return results


if __name__ == '__main__':
    import json
    from pathlib import Path

    df = simulate()
    out = Path(__file__).parent / 'data'
    out.mkdir(exist_ok=True)
    df.to_csv(out / 'escenario_semestre.csv', index=False)
    print(f'Escenario: {len(df)} días-edificio, {df["buildingId"].nunique()} edificios, '
          f'{df["date"].min():%Y-%m-%d} a {df["date"].max():%Y-%m-%d}')
    print(json.dumps(evaluate(df), indent=2, ensure_ascii=False))

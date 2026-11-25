# labeling.py
"""
Etiquetado y evaluación de los modelos de demanda de movilidad y saturación (versión 3).

Antes, la etiqueta se calculaba con una fórmula fija sobre las mismas variables que recibía el
modelo (p. ej. demanda = 0.4·vistas + 0.3·visitantes + 10·eventos), así que el clasificador solo
reproducía esa fórmula y su exactitud no medía nada útil.

Ahora:
  1. El objetivo es el DÍA SIGUIENTE: con lo observado hasta hoy se predice el nivel de mañana.
  2. Los niveles se definen con cuantiles del historial de cada edificio, calculados SOLO con el
     periodo de entrenamiento (un edificio concurrido y uno tranquilo tienen umbrales distintos).
  3. La evaluación separa por fecha (entrenar con el pasado, probar con el futuro) y compara
     contra una línea base de persistencia ("mañana será igual que hoy").

Todas las funciones trabajan con DataFrames de pandas para poder probarlas sin MongoDB.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

DEMAND_LABELS = ['Baja', 'Media', 'Alta']
SATURATION_LABELS = {0: 'Normal', 1: 'Baja', 2: 'Media', 3: 'Alta'}

# Cuantiles del historial de cada edificio que separan los niveles.
DEMAND_QUANTILES = (1 / 3, 2 / 3)          # Baja | Media | Alta (tercios)
SATURATION_QUANTILES = (0.50, 0.75, 0.90)  # Normal | Baja | Media | Alta

# Un edificio con menos días de entrenamiento usa los umbrales globales.
MIN_DAYS_PER_BUILDING = 14

FEATURES = [
    'viewsRel',          # vistas de hoy / promedio histórico del edificio
    'uniqueRel',         # visitantes únicos de hoy / promedio histórico
    'peakRel',           # visitas en la hora pico de hoy / promedio histórico
    'ma7Rel',            # promedio móvil de 7 días / promedio histórico
    'lastWeekRel',       # vistas del mismo día de la semana anterior al objetivo / promedio
    'targetDayOfWeek',   # día de la semana que se predice (0 = lunes)
    'targetEventsCount', # eventos programados para el día que se predice
    'averageViewDuration',
]

REQUIRED_COLUMNS = ['buildingId', 'date', 'viewCount', 'uniqueVisitors', 'peakVisits',
                    'averageViewDuration', 'eventsCount']


@dataclass
class Thresholds:
    """Umbrales por edificio aprendidos del periodo de entrenamiento."""
    demand: dict = field(default_factory=dict)       # buildingId -> [q1, q2]
    saturation: dict = field(default_factory=dict)   # buildingId -> [q50, q75, q90]
    mean_views: dict = field(default_factory=dict)   # buildingId -> promedio de vistas
    mean_unique: dict = field(default_factory=dict)
    mean_peak: dict = field(default_factory=dict)
    global_demand: list = field(default_factory=list)
    global_saturation: list = field(default_factory=list)
    global_mean_views: float = 1.0
    global_mean_unique: float = 1.0
    global_mean_peak: float = 1.0

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    @classmethod
    def from_dict(cls, data: dict) -> 'Thresholds':
        return cls(**data)


def prepare_daily(records: pd.DataFrame) -> pd.DataFrame:
    """Una fila por edificio y día (suma registros duplicados del mismo día)."""
    missing = [c for c in REQUIRED_COLUMNS if c not in records.columns]
    if missing:
        raise ValueError(f'Faltan columnas: {missing}')
    df = records[REQUIRED_COLUMNS].copy()
    df['buildingId'] = df['buildingId'].astype(str)
    df['date'] = pd.to_datetime(df['date']).dt.normalize()
    daily = (df.groupby(['buildingId', 'date'], as_index=False)
               .agg(viewCount=('viewCount', 'sum'),
                    uniqueVisitors=('uniqueVisitors', 'sum'),
                    peakVisits=('peakVisits', 'max'),
                    averageViewDuration=('averageViewDuration', 'mean'),
                    eventsCount=('eventsCount', 'sum')))
    return daily.sort_values(['buildingId', 'date']).reset_index(drop=True)


def add_history_and_target(daily: pd.DataFrame) -> pd.DataFrame:
    """
    Agrega variables de historial (solo pasado y presente) y los valores del día siguiente.
    Las filas sin día siguiente quedan con objetivo vacío y no sirven para entrenar.
    """
    df = daily.copy()
    df['viewsMa7'] = (df.groupby('buildingId')['viewCount']
                        .transform(lambda s: s.rolling(7, min_periods=1).mean()))

    by_key = df.set_index(['buildingId', 'date'])
    target_date = df['date'] + pd.Timedelta(days=1)
    last_week_date = target_date - pd.Timedelta(days=7)

    def lookup(column: str, dates: pd.Series) -> pd.Series:
        idx = pd.MultiIndex.from_arrays([df['buildingId'], dates])
        return pd.Series(by_key[column].reindex(idx).to_numpy(), index=df.index)

    df['targetDate'] = target_date
    df['targetDayOfWeek'] = target_date.dt.weekday
    df['targetViews'] = lookup('viewCount', target_date)
    df['targetPeakVisits'] = lookup('peakVisits', target_date)
    # Los eventos del día siguiente se conocen de antemano (están programados).
    df['targetEventsCount'] = lookup('eventsCount', target_date).fillna(0)
    df['viewsLastWeek'] = lookup('viewCount', last_week_date)
    df['viewsLastWeek'] = df['viewsLastWeek'].fillna(df['viewsMa7'])
    return df


def temporal_split(df: pd.DataFrame, test_fraction: float = 0.2):
    """Separa por fecha: los últimos días quedan para prueba. Devuelve (train, test, fecha_corte)."""
    dates = np.sort(df['date'].unique())
    if len(dates) < 5:
        raise ValueError('Se necesitan al menos 5 días distintos para una separación temporal')
    cut_index = max(1, int(round(len(dates) * (1 - test_fraction))))
    cutoff = pd.Timestamp(dates[min(cut_index, len(dates) - 1)])
    return df[df['date'] < cutoff].copy(), df[df['date'] >= cutoff].copy(), cutoff


def fit_thresholds(train: pd.DataFrame) -> Thresholds:
    """Cuantiles y promedios por edificio, usando SOLO el periodo de entrenamiento."""
    th = Thresholds(
        global_demand=[float(q) for q in train['viewCount'].quantile(DEMAND_QUANTILES)],
        global_saturation=[float(q) for q in train['peakVisits'].quantile(SATURATION_QUANTILES)],
        global_mean_views=float(max(train['viewCount'].mean(), 1.0)),
        global_mean_unique=float(max(train['uniqueVisitors'].mean(), 1.0)),
        global_mean_peak=float(max(train['peakVisits'].mean(), 1.0)),
    )
    for building, g in train.groupby('buildingId'):
        th.mean_views[building] = float(max(g['viewCount'].mean(), 1.0))
        th.mean_unique[building] = float(max(g['uniqueVisitors'].mean(), 1.0))
        th.mean_peak[building] = float(max(g['peakVisits'].mean(), 1.0))
        if len(g) >= MIN_DAYS_PER_BUILDING:
            th.demand[building] = [float(q) for q in g['viewCount'].quantile(DEMAND_QUANTILES)]
            th.saturation[building] = [float(q) for q in g['peakVisits'].quantile(SATURATION_QUANTILES)]
    return th


def _level(value: float, cuts: list) -> int:
    """Índice del nivel: cuántos umbrales supera el valor."""
    return int(sum(value > c for c in cuts))


def demand_level(building: str, views: float, th: Thresholds) -> str:
    return DEMAND_LABELS[_level(views, th.demand.get(building, th.global_demand))]


def saturation_level(building: str, peak: float, th: Thresholds) -> int:
    return _level(peak, th.saturation.get(building, th.global_saturation))


def add_features(df: pd.DataFrame, th: Thresholds) -> pd.DataFrame:
    """Variables relativas al promedio histórico de cada edificio (comparables entre edificios)."""
    out = df.copy()
    mv = out['buildingId'].map(th.mean_views).fillna(th.global_mean_views)
    mu = out['buildingId'].map(th.mean_unique).fillna(th.global_mean_unique)
    mp = out['buildingId'].map(th.mean_peak).fillna(th.global_mean_peak)
    out['viewsRel'] = out['viewCount'] / mv
    out['uniqueRel'] = out['uniqueVisitors'] / mu
    out['peakRel'] = out['peakVisits'] / mp
    out['ma7Rel'] = out['viewsMa7'] / mv
    out['lastWeekRel'] = out['viewsLastWeek'] / mv
    return out


def add_labels(df: pd.DataFrame, th: Thresholds) -> pd.DataFrame:
    """Etiquetas del día siguiente con los umbrales del entrenamiento. Quita filas sin día siguiente."""
    out = df.dropna(subset=['targetViews', 'targetPeakVisits']).copy()
    out['mobility_demand'] = [demand_level(b, v, th) for b, v in zip(out['buildingId'], out['targetViews'])]
    out['saturationLevel'] = [saturation_level(b, v, th) for b, v in zip(out['buildingId'], out['targetPeakVisits'])]
    return out


def persistence_baseline(df: pd.DataFrame, th: Thresholds):
    """Línea base: el nivel de mañana es el nivel de hoy."""
    demand = [demand_level(b, v, th) for b, v in zip(df['buildingId'], df['viewCount'])]
    saturation = [saturation_level(b, v, th) for b, v in zip(df['buildingId'], df['peakVisits'])]
    return demand, saturation


def classification_metrics(y_true, y_pred) -> dict:
    from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score
    return {
        'accuracy': round(float(accuracy_score(y_true, y_pred)), 4),
        'balanced_accuracy': round(float(balanced_accuracy_score(y_true, y_pred)), 4),
        'macro_f1': round(float(f1_score(y_true, y_pred, average='macro', zero_division=0)), 4),
    }


def build_datasets(records: pd.DataFrame, test_fraction: float = 0.2):
    """
    Flujo completo sin fuga de información:
    registros → días → historial y objetivo → separación temporal → umbrales del entrenamiento
    → variables relativas y etiquetas.
    """
    daily = add_history_and_target(prepare_daily(records))
    train, test, cutoff = temporal_split(daily, test_fraction)
    # Un día de entrenamiento cuyo objetivo cae en el periodo de prueba se descarta.
    train = train[train['targetDate'] < cutoff]
    th = fit_thresholds(train)
    train = add_labels(add_features(train, th), th)
    test = add_labels(add_features(test, th), th)
    return train, test, th, cutoff

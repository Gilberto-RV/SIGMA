# train_all_models.py
"""
Script para re-entrenar todos los modelos ML a la vez
Usa datos de los 13 edificios modulares
"""

import sys
import os
from pathlib import Path
from datetime import datetime

# Importar extractores
from data_extractor_updated import (
    extract_event_data,
    extract_mobility_data,
    extract_saturation_data,
    verify_data_quality
)

def ensure_directories():
    """Crear directorios necesarios"""
    dirs = ['data', 'models']
    for dir_name in dirs:
        Path(dir_name).mkdir(exist_ok=True)
        print(f'✅ Directorio {dir_name}/ verificado')

def train_attendance_model():
    """Entrenar modelo de predicción de asistencia"""
    print('\n' + '='*60)
    print('1️⃣  MODELO DE PREDICCIÓN DE ASISTENCIA A EVENTOS')
    print('='*60)
    
    try:
        # Extraer datos
        print('📊 Extrayendo datos de eventos...')
        df = extract_event_data(days_back=90)
        
        if len(df) < 10:
            print('❌ No hay suficientes datos para entrenar')
            print('   Ejecuta: cd ../../backend && npm run generate-fake-data')
            return False
        
        # Importar librerías ML
        from sklearn.model_selection import train_test_split
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.metrics import mean_squared_error, r2_score
        import joblib
        import json
        
        # Preparar features y target
        feature_columns = ['viewCount', 'uniqueVisitors', 'dayOfWeek', 'hour', 'category_count', 'popularityScore']
        X = df[feature_columns]
        y = df['attendance']
        
        # Split
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42
        )
        
        # Entrenar
        print('🎯 Entrenando modelo...')
        model = RandomForestRegressor(
            n_estimators=100,
            max_depth=10,
            random_state=42,
            min_samples_split=5,
            min_samples_leaf=2
        )
        model.fit(X_train, y_train)
        
        # Evaluar
        y_pred = model.predict(X_test)
        r2 = r2_score(y_test, y_pred)
        mse = mean_squared_error(y_test, y_pred)
        
        print(f'📏 R² Score: {r2:.4f}')
        print(f'📏 MSE: {mse:.4f}')
        
        # Guardar modelo
        model_path = 'models/attendance_predictor.pkl'
        joblib.dump(model, model_path)
        print(f'💾 Modelo guardado en {model_path}')
        
        # Guardar metadata
        metadata = {
            'model_type': 'RandomForestRegressor',
            'trained_on': datetime.now().isoformat(),
            'features': feature_columns,
            'n_samples': len(df),
            'r2_score': float(r2),
            'mse': float(mse),
            'hyperparameters': {
                'n_estimators': 100,
                'max_depth': 10,
                'random_state': 42
            }
        }
        
        with open('models/attendance_predictor_metadata.json', 'w') as f:
            json.dump(metadata, f, indent=2)
        
        print('✅ Modelo de asistencia entrenado correctamente')
        return True
        
    except Exception as e:
        print(f'❌ Error entrenando modelo de asistencia: {e}')
        return False

def _train_next_day_classifier(records, target, labels, model_name, bundle_path, metadata_path):
    """
    Entrena un clasificador del nivel del día siguiente (etiquetado v3, ver labeling.py) y lo
    compara contra la línea base de persistencia con una separación temporal.
    """
    import json
    import joblib
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import classification_report
    from labeling import (FEATURES, build_datasets, classification_metrics,
                          persistence_baseline)

    train, test, th, cutoff = build_datasets(records)
    if len(train) < 30 or len(test) < 10:
        print(f'❌ Datos insuficientes para {model_name}: {len(train)} de entrenamiento, {len(test)} de prueba')
        return False

    model = RandomForestClassifier(
        n_estimators=200,
        max_depth=10,
        min_samples_leaf=3,
        class_weight='balanced',
        random_state=42,
        n_jobs=-1,
    )
    model.fit(train[FEATURES], train[target])
    y_pred = model.predict(test[FEATURES])

    base_demand, base_saturation = persistence_baseline(test, th)
    baseline = base_demand if target == 'mobility_demand' else base_saturation

    metrics = classification_metrics(test[target], y_pred)
    baseline_metrics = classification_metrics(test[target], baseline)
    print(f'📏 Modelo:      {metrics}')
    print(f'📏 Línea base:  {baseline_metrics}  (persistencia: mañana = hoy)')
    present = sorted(test[target].unique(), key=lambda c: list(labels).index(c))
    print(classification_report(test[target], y_pred, labels=present,
                                target_names=[str(labels[c]) if isinstance(labels, dict) else str(c) for c in present],
                                zero_division=0))

    joblib.dump({'model': model, 'thresholds': th.to_dict(), 'features': FEATURES,
                 'labeling_version': 3}, bundle_path)

    # Origen de los datos: solo el generador marca sus registros; el resto queda "sin marca".
    tagged = int((records['isSynthetic'] == True).sum()) if 'isSynthetic' in records.columns else 0  # noqa: E712
    data_origin = {'synthetic_tagged': tagged, 'untagged': int(len(records) - tagged)}

    metadata = {
        'model_type': 'RandomForestClassifier',
        'labeling_version': 3,
        'labeling': 'Nivel del día siguiente con cuantiles del historial de cada edificio (solo entrenamiento)',
        'validation': 'Separación temporal: entrenamiento antes de la fecha de corte, prueba después',
        'trained_on': datetime.now().isoformat(),
        'features': FEATURES,
        'classes': [labels[c] if isinstance(labels, dict) else c for c in sorted(train[target].unique(), key=lambda c: list(labels).index(c))],
        'period': {
            'from': str(records['date'].min())[:10],
            'to': str(records['date'].max())[:10],
            'cutoff': str(cutoff)[:10],
        },
        'n_train': int(len(train)),
        'n_test': int(len(test)),
        'n_buildings': int(records['buildingId'].nunique()),
        'data_origin': data_origin,
        'metrics': metrics,
        'baseline_persistence': baseline_metrics,
        'accuracy': metrics['accuracy'],
        'hyperparameters': {
            'n_estimators': 200, 'max_depth': 10, 'min_samples_leaf': 3,
            'class_weight': 'balanced', 'random_state': 42,
        },
    }
    with open(metadata_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    print(f'💾 {model_name} guardado en {bundle_path}')
    return True


def _daily_records(days_back=None):
    from data_extractor_updated import extract_building_daily_records
    days_back = days_back or int(os.getenv('ML_TRAINING_DAYS', '400'))
    return extract_building_daily_records(days_back=days_back)


def train_mobility_model(records=None):
    """Demanda de movilidad del día siguiente: Baja, Media o Alta respecto al historial del edificio."""
    print('\n' + '='*60)
    print('2️⃣  MODELO DE DEMANDA DE MOVILIDAD (día siguiente)')
    print('='*60)
    try:
        from labeling import DEMAND_LABELS
        records = _daily_records() if records is None else records
        return _train_next_day_classifier(
            records, 'mobility_demand', DEMAND_LABELS, 'Modelo de movilidad',
            'models/mobility_demand_predictor.pkl', 'models/mobility_demand_predictor_metadata.json')
    except Exception as e:
        print(f'❌ Error entrenando modelo de movilidad: {e}')
        import traceback
        traceback.print_exc()
        return False


def train_saturation_model(records=None):
    """Saturación del día siguiente: Normal, Baja, Media o Alta según los cuantiles del edificio."""
    print('\n' + '='*60)
    print('3️⃣  MODELO DE NIVEL DE SATURACIÓN (día siguiente)')
    print('='*60)
    try:
        from labeling import SATURATION_LABELS
        records = _daily_records() if records is None else records
        return _train_next_day_classifier(
            records, 'saturationLevel', SATURATION_LABELS, 'Modelo de saturación',
            'models/saturation_predictor.pkl', 'models/saturation_predictor_metadata.json')
    except Exception as e:
        print(f'❌ Error entrenando modelo de saturación: {e}')
        import traceback
        traceback.print_exc()
        return False


def main():
    """Entrenar todos los modelos"""
    print('\n' + '='*60)
    print('🚀 ENTRENAMIENTO DE TODOS LOS MODELOS ML')
    print('   13 Edificios Modulares')
    print('='*60)
    
    # Verificar calidad de datos
    print('\n🔍 Verificando datos en MongoDB...')
    verify_data_quality()
    
    print('\n⏳ Preparando entorno...')
    ensure_directories()
    
    # Resultados
    results = {
        'attendance': False,
        'mobility': False,
        'saturation': False
    }
    
    # Entrenar cada modelo
    results['attendance'] = train_attendance_model()
    daily_records = _daily_records()
    results['mobility'] = train_mobility_model(daily_records)
    results['saturation'] = train_saturation_model(daily_records)
    
    # Resumen final
    print('\n' + '='*60)
    print('📊 RESUMEN DE ENTRENAMIENTO')
    print('='*60)
    
    success_count = sum(results.values())
    total_count = len(results)
    
    for model_name, success in results.items():
        status = '✅' if success else '❌'
        print(f'{status} {model_name.capitalize()}: {"Éxito" if success else "Error"}')
    
    print('\n' + '='*60)
    if success_count == total_count:
        print('🎉 TODOS LOS MODELOS ENTRENADOS EXITOSAMENTE')
        print('='*60)
        print('\n📝 Siguiente paso:')
        print('   python main.py  # Iniciar servicio ML')
        print()
        return 0
    else:
        print(f'⚠️  {success_count}/{total_count} MODELOS ENTRENADOS')
        print('='*60)
        print('\n💡 Verifica los errores arriba y:')
        print('   1. Asegúrate de tener datos en MongoDB')
        print('   2. Ejecuta: cd ../../backend && npm run generate-fake-data')
        print('   3. Vuelve a ejecutar este script')
        print()
        return 1

if __name__ == '__main__':
    try:
        exit_code = main()
        sys.exit(exit_code)
    except KeyboardInterrupt:
        print('\n\n❌ Entrenamiento cancelado por el usuario')
        sys.exit(1)
    except Exception as e:
        print(f'\n\n❌ Error fatal: {e}')
        import traceback
        traceback.print_exc()
        sys.exit(1)

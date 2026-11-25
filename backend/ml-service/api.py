# api.py
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import hmac
import joblib
import numpy as np
import pandas as pd
import warnings
from datetime import datetime
import json
import os
from config import MODELS_DIR, ML_API_KEY, ML_CORS_ORIGINS

# Silenciar advertencias de feature names de scikit-learn
warnings.filterwarnings('ignore', category=UserWarning)

app = FastAPI(title="ML Service - SIGMA-BULL", version="1.0.0")

# CORS: por defecto ningún origen de navegador (el servicio lo consume el backend).
app.add_middleware(
    CORSMiddleware,
    allow_origins=ML_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)

# Rutas que requieren la clave compartida con el backend. "/" y "/health" quedan abiertas.
PROTECTED_PREFIXES = ("/predict", "/model")

if not ML_API_KEY:
    print("⚠️  ML_API_KEY no está definida: /predict y /model quedan sin protección (solo desarrollo).")


@app.middleware("http")
async def require_api_key(request: Request, call_next):
    if ML_API_KEY and request.method != "OPTIONS" and request.url.path.startswith(PROTECTED_PREFIXES):
        provided = request.headers.get("x-api-key", "")
        if not hmac.compare_digest(provided.encode(), ML_API_KEY.encode()):
            return JSONResponse(status_code=401, content={"detail": "API key inválida o ausente"})
    return await call_next(request)

# Cargar modelos al iniciar
attendance_model = None
attendance_metadata = None
mobility_model = None
mobility_metadata = None
mobility_label_encoder = None
mobility_thresholds = None
saturation_model = None
saturation_metadata = None
saturation_thresholds = None

def load_attendance_model():
    """Cargar el modelo de predicción de asistencia"""
    global attendance_model, attendance_metadata
    
    model_path = f'{MODELS_DIR}/attendance_predictor.pkl'
    metadata_path = f'{MODELS_DIR}/attendance_predictor_metadata.json'
    
    if os.path.exists(model_path):
        loaded = joblib.load(model_path)
        if isinstance(loaded, dict) and 'model' in loaded:
            attendance_model = loaded['model']
        else:
            attendance_model = loaded
            
        if os.path.exists(metadata_path):
            with open(metadata_path, 'r') as f:
                attendance_metadata = json.load(f)
        print(f'✅ Modelo de asistencia cargado: {model_path}')
    else:
        print(f'⚠️  Modelo de asistencia no encontrado en {model_path}')

def load_mobility_model():
    """Cargar el modelo de predicción de movilidad"""
    global mobility_model, mobility_metadata, mobility_label_encoder, mobility_thresholds
    
    model_path = f'{MODELS_DIR}/mobility_demand_predictor.pkl'
    metadata_path = f'{MODELS_DIR}/mobility_demand_predictor_metadata.json'
    
    if os.path.exists(model_path):
        loaded = joblib.load(model_path)
        if isinstance(loaded, dict) and 'model' in loaded:
            mobility_model = loaded['model']
            mobility_label_encoder = loaded.get('label_encoder')
            mobility_thresholds = loaded.get('thresholds')
        else:
            mobility_model = loaded
            mobility_label_encoder = None
            mobility_thresholds = None
            
        if os.path.exists(metadata_path):
            with open(metadata_path, 'r') as f:
                mobility_metadata = json.load(f)
        print(f'✅ Modelo de movilidad cargado: {model_path}')
    else:
        print(f'⚠️  Modelo de movilidad no encontrado en {model_path}')

def load_saturation_model():
    """Cargar el modelo de predicción de saturación"""
    global saturation_model, saturation_metadata, saturation_thresholds
    
    model_path = f'{MODELS_DIR}/saturation_predictor.pkl'
    metadata_path = f'{MODELS_DIR}/saturation_predictor_metadata.json'
    
    if os.path.exists(model_path):
        loaded = joblib.load(model_path)
        if isinstance(loaded, dict) and 'model' in loaded:
            saturation_model = loaded['model']
            saturation_thresholds = loaded.get('thresholds')
        else:
            saturation_model = loaded
            saturation_thresholds = None
            
        if os.path.exists(metadata_path):
            with open(metadata_path, 'r') as f:
                saturation_metadata = json.load(f)
        print(f'✅ Modelo de saturación cargado: {model_path}')
    else:
        print(f'⚠️  Modelo de saturación no encontrado en {model_path}')

# Cargar modelos al iniciar
try:
    load_attendance_model()
    load_mobility_model()
    load_saturation_model()
except Exception as e:
    print(f'⚠️  Error cargando modelos: {e}')
    print('⚠️  Algunas predicciones pueden no estar disponibles hasta entrenar los modelos.')

# Schemas
class AttendancePredictionRequest(BaseModel):
    viewCount: int = 0
    uniqueVisitors: int = 0
    dayOfWeek: int = None  # 0=Lunes, 6=Domingo
    hour: int = None
    category_count: int = 1
    popularityScore: float = 0.0
    date_time: str = None  # ISO format, opcional para calcular dayOfWeek y hour

class MobilityPredictionRequest(BaseModel):
    viewCount: int = 0
    uniqueVisitors: int = 0
    dayOfWeek: int = None
    hour: int = None
    peakHour: int = None
    eventsCount: int = 0
    averageViewDuration: float = 0.0
    date_time: str = None
    peakVisits: int = None
    # Etiquetado v3 (día siguiente). Opcionales: si faltan se usan valores neutros.
    buildingId: str = None
    viewsMa7: float = None
    viewsLastWeek: float = None
    targetDayOfWeek: int = None  # 0=Lunes, día que se predice
    targetEventsCount: int = None

class SaturationPredictionRequest(BaseModel):
    viewCount: int = 0
    uniqueVisitors: int = 0
    dayOfWeek: int = None
    hour: int = None
    peakVisits: int = 0
    averageViewDuration: float = 0.0
    popularityScore: float = 0.0
    type: int = 0  # 0 = Edificio, 1 = Evento
    date_time: str = None
    # Etiquetado v3 (día siguiente). Opcionales: si faltan se usan valores neutros.
    buildingId: str = None
    viewsMa7: float = None
    viewsLastWeek: float = None
    targetDayOfWeek: int = None  # 0=Lunes, día que se predice
    targetEventsCount: int = None

class PredictionResponse(BaseModel):
    prediction: int
    confidence: float = 0.0
    model_type: str = "unknown"
    features_used: list = []
    level: str = None    # Baja, Media o Alta (modelo v3)
    horizon: str = None  # "dia_siguiente" en el modelo v3

class SaturationPredictionResponse(BaseModel):
    saturationLevel: int  # 0=Normal, 1=Baja, 2=Media, 3=Alta
    saturationLabel: str
    confidence: float = 0.0
    model_type: str = "unknown"
    features_used: list = []
    horizon: str = None

def uses_next_day_model(metadata, thresholds):
    return bool(metadata) and metadata.get('labeling_version') == 3 and bool(thresholds)


def next_day_features(request, thresholds, day_of_week, events_today=0):
    """
    Variables del etiquetado v3 (ver labeling.py) a partir de la solicitud.
    Lo que falte toma un valor neutro: igual al promedio histórico del edificio.
    """
    from labeling import FEATURES, Thresholds, add_features
    th = Thresholds.from_dict(thresholds)
    building = str(request.buildingId) if request.buildingId else '__sin_edificio__'
    views = float(request.viewCount or 0)
    ma7 = float(request.viewsMa7) if request.viewsMa7 is not None else views
    last_week = float(request.viewsLastWeek) if request.viewsLastWeek is not None else ma7
    peak = getattr(request, 'peakVisits', None)
    if not peak:
        peak = th.mean_peak.get(building, th.global_mean_peak)
    target_dow = request.targetDayOfWeek if request.targetDayOfWeek is not None else (day_of_week + 1) % 7
    target_events = request.targetEventsCount if request.targetEventsCount is not None else events_today
    row = pd.DataFrame([{
        'buildingId': building,
        'viewCount': views,
        'uniqueVisitors': float(request.uniqueVisitors or 0),
        'peakVisits': float(peak),
        'viewsMa7': ma7,
        'viewsLastWeek': last_week,
        'averageViewDuration': float(request.averageViewDuration or 0),
        'targetDayOfWeek': int(target_dow),
        'targetEventsCount': int(target_events or 0),
    }])
    return add_features(row, th)[FEATURES], FEATURES


@app.get("/")
async def root():
    """Endpoint raíz"""
    return {
        "service": "ML Service - INNOVATEC",
        "status": "ok",
        "models_loaded": {
            "attendance": attendance_model is not None,
            "mobility": mobility_model is not None,
            "saturation": saturation_model is not None
        },
        "version": "2.0.0"
    }

@app.get("/health")
async def health():
    """Health check"""
    return {
        "status": "ok",
        "models_loaded": {
            "attendance": attendance_model is not None,
            "mobility": mobility_model is not None,
            "saturation": saturation_model is not None
        },
        "timestamp": datetime.now().isoformat()
    }

@app.post("/predict/attendance", response_model=PredictionResponse)
async def predict_attendance(request: AttendancePredictionRequest):
    """
    Predecir asistencia a un evento
    """
    if attendance_model is None:
        raise HTTPException(
            status_code=503,
            detail="Modelo de asistencia no disponible. Por favor, entrena el modelo primero ejecutando train_model.py"
        )
    
    try:
        # Calcular dayOfWeek y hour si no están proporcionados pero hay date_time
        day_of_week = request.dayOfWeek
        hour = request.hour
        
        if request.date_time and (day_of_week is None or hour is None):
            try:
                event_date = datetime.fromisoformat(request.date_time.replace('Z', '+00:00'))
                if day_of_week is None:
                    day_of_week = event_date.weekday()
                if hour is None:
                    hour = event_date.hour
            except:
                pass
        
        # Valores por defecto si aún faltan
        if day_of_week is None:
            day_of_week = datetime.now().weekday()
        if hour is None:
            hour = 12  # Medio día por defecto
        
        # Preparar features en el mismo orden que se entrenó
        features_order = attendance_metadata.get('features', [
            'viewCount', 'uniqueVisitors', 'dayOfWeek', 'hour', 'category_count', 'popularityScore'
        ])
        
        features_dict = {
            'viewCount': request.viewCount,
            'uniqueVisitors': request.uniqueVisitors,
            'dayOfWeek': day_of_week,
            'hour': hour,
            'category_count': request.category_count,
            'popularityScore': request.popularityScore
        }
        
        # Crear DataFrame de features en el orden correcto
        features = pd.DataFrame([[features_dict[f] for f in features_order]], columns=features_order)
        
        # Predecir
        prediction = attendance_model.predict(features)[0]
        
        # Asegurar que la predicción no sea negativa
        prediction = max(0, int(prediction))
        
        # Calcular confianza
        confidence = min(1.0, max(0.0, 0.7))
        
        return PredictionResponse(
            prediction=prediction,
            confidence=confidence,
            model_type=attendance_metadata.get('model_type', 'unknown'),
            features_used=features_order
        )
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error en predicción: {str(e)}")

@app.post("/predict/mobility", response_model=PredictionResponse)
async def predict_mobility(request: MobilityPredictionRequest):
    """
    Predecir demanda de movilidad en un edificio/área
    """
    if mobility_model is None:
        raise HTTPException(
            status_code=503,
            detail="Modelo de movilidad no disponible. Por favor, entrena el modelo primero ejecutando train_mobility_model.py"
        )
    
    try:
        day_of_week = request.dayOfWeek
        hour = request.hour
        peak_hour = request.peakHour
        
        if request.date_time:
            try:
                event_date = datetime.fromisoformat(request.date_time.replace('Z', '+00:00'))
                if day_of_week is None:
                    day_of_week = event_date.weekday()
                if hour is None:
                    hour = event_date.hour
            except:
                pass
        
        if day_of_week is None:
            day_of_week = datetime.now().weekday()
        if hour is None:
            hour = 12
        if peak_hour is None:
            peak_hour = hour

        if uses_next_day_model(mobility_metadata, mobility_thresholds):
            features, features_order = next_day_features(request, mobility_thresholds, day_of_week, request.eventsCount)
            level = str(mobility_model.predict(features)[0])
            confidence = float(max(mobility_model.predict_proba(features)[0]))
            demand_map = {'Baja': 35, 'Media': 85, 'Alta': 160}
            return PredictionResponse(
                prediction=demand_map.get(level, 85),
                confidence=confidence,
                model_type=mobility_metadata.get('model_type', 'unknown'),
                features_used=features_order,
                level=level,
                horizon='dia_siguiente'
            )
        
        features_order = mobility_metadata.get('features', [
            'viewCount', 'uniqueVisitors', 'dayOfWeek', 'hour', 'peakHour', 'eventsCount', 'averageViewDuration'
        ])
        
        features_dict = {
            'viewCount': request.viewCount,
            'uniqueVisitors': request.uniqueVisitors,
            'dayOfWeek': day_of_week,
            'hour': hour,
            'peakHour': peak_hour,
            'eventsCount': request.eventsCount,
            'averageViewDuration': request.averageViewDuration
        }
        
        features = pd.DataFrame([[features_dict[f] for f in features_order]], columns=features_order)
        
        if mobility_label_encoder and hasattr(mobility_label_encoder, 'inverse_transform'):
            raw_pred = mobility_model.predict(features)[0]
            try:
                class_val = mobility_label_encoder.inverse_transform([raw_pred])[0]
                if str(class_val).isdigit():
                    prediction = int(class_val)
                else:
                    demand_map = {'Baja': 35, 'Media': 85, 'Alta': 160, 'Muy Alta': 250}
                    prediction = demand_map.get(str(class_val), max(10, int(request.uniqueVisitors * 1.5 or 50)))
            except:
                prediction = max(10, int(request.uniqueVisitors * 1.5 or 50))
        else:
            prediction = max(0, int(float(mobility_model.predict(features)[0])))

        confidence = min(1.0, max(0.0, 0.75))
        
        return PredictionResponse(
            prediction=prediction,
            confidence=confidence,
            model_type=mobility_metadata.get('model_type', 'unknown'),
            features_used=features_order
        )
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error en predicción de movilidad: {str(e)}")

@app.post("/predict/saturation", response_model=SaturationPredictionResponse)
async def predict_saturation(request: SaturationPredictionRequest):
    """
    Predecir nivel de saturación (Normal, Baja, Media, Alta)
    """
    if saturation_model is None:
        raise HTTPException(
            status_code=503,
            detail="Modelo de saturación no disponible. Por favor, entrena el modelo primero ejecutando train_saturation_model.py"
        )
    
    try:
        day_of_week = request.dayOfWeek
        hour = request.hour
        
        if request.date_time:
            try:
                event_date = datetime.fromisoformat(request.date_time.replace('Z', '+00:00'))
                if day_of_week is None:
                    day_of_week = event_date.weekday()
                if hour is None:
                    hour = event_date.hour
            except:
                pass
        
        if day_of_week is None:
            day_of_week = datetime.now().weekday()
        if hour is None:
            hour = 12

        if uses_next_day_model(saturation_metadata, saturation_thresholds):
            features, features_order = next_day_features(request, saturation_thresholds, day_of_week)
            level = int(saturation_model.predict(features)[0])
            confidence = float(max(saturation_model.predict_proba(features)[0]))
            labels = {0: 'Normal', 1: 'Baja', 2: 'Media', 3: 'Alta'}
            return SaturationPredictionResponse(
                saturationLevel=level,
                saturationLabel=labels.get(level, 'Normal'),
                confidence=confidence,
                model_type=saturation_metadata.get('model_type', 'unknown'),
                features_used=features_order,
                horizon='dia_siguiente'
            )
        
        features_order = saturation_metadata.get('features', [
            'viewCount', 'uniqueVisitors', 'dayOfWeek', 'hour', 'peakVisits', 'averageViewDuration', 'type', 'popularityScore'
        ])
        
        features_dict = {
            'viewCount': request.viewCount,
            'uniqueVisitors': request.uniqueVisitors,
            'dayOfWeek': day_of_week,
            'hour': hour,
            'peakVisits': request.peakVisits,
            'averageViewDuration': request.averageViewDuration,
            'type': request.type,
            'popularityScore': request.popularityScore
        }
        
        features = pd.DataFrame([[features_dict[f] for f in features_order]], columns=features_order)
        saturation_level = int(saturation_model.predict(features)[0])
        
        # Etiquetas de saturación
        labels = {0: 'Normal', 1: 'Baja', 2: 'Media', 3: 'Alta'}
        saturation_label = labels.get(saturation_level, 'Normal')
        
        # Calcular probabilidades para confianza
        if hasattr(saturation_model, 'predict_proba'):
            probas = saturation_model.predict_proba(features)[0]
            confidence = float(max(probas))
        else:
            confidence = 0.7
        
        return SaturationPredictionResponse(
            saturationLevel=saturation_level,
            saturationLabel=saturation_label,
            confidence=confidence,
            model_type=saturation_metadata.get('model_type', 'unknown'),
            features_used=features_order
        )
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error en predicción de saturación: {str(e)}")

@app.get("/model/info")
async def model_info():
    """Información de todos los modelos"""
    return {
        "attendance": attendance_metadata if attendance_metadata else None,
        "mobility": mobility_metadata if mobility_metadata else None,
        "saturation": saturation_metadata if saturation_metadata else None
    }

@app.post("/model/reload")
async def reload_model():
    """Recargar todos los modelos (útil después de re-entrenamiento)"""
    try:
        load_attendance_model()
        load_mobility_model()
        load_saturation_model()
        return {
            "status": "success",
            "message": "Modelos recargados correctamente",
            "models_loaded": {
                "attendance": attendance_model is not None,
                "mobility": mobility_model is not None,
                "saturation": saturation_model is not None
            }
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error recargando modelos: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    from config import ML_PORT, ML_HOST
    uvicorn.run(app, host=ML_HOST, port=ML_PORT)


// services/mlService.js
import axios from 'axios';

const ML_SERVICE_URL = process.env.ML_SERVICE_URL || 'http://localhost:8000';

// Cliente del servicio ML: envía la clave compartida (ML_API_KEY) y no espera indefinidamente.
const mlClient = axios.create({
  baseURL: ML_SERVICE_URL,
  timeout: 10000,
  headers: process.env.ML_API_KEY ? { 'X-API-Key': process.env.ML_API_KEY } : {},
});

/**
 * Predecir asistencia a un evento
 */
export const predictEventAttendance = async (eventData) => {
  try {
    const response = await mlClient.post('/predict/attendance', {
      viewCount: eventData.viewCount || 0,
      uniqueVisitors: eventData.uniqueVisitors || 0,
      dayOfWeek: eventData.dayOfWeek,
      hour: eventData.hour,
      category_count: eventData.category_count || 1,
      popularityScore: eventData.popularityScore || 0,
      date_time: eventData.date_time
    });

    return response.data;
  } catch (error) {
    console.error('Error en predicción ML:', error.message);
    
    // Fallback: cálculo simple si ML service no está disponible o falla
    console.log('⚠️  ML Service error, usando cálculo de fallback inteligente');
    return {
      prediction: calculateSimpleAttendancePrediction(eventData),
      confidence: 0.7,
      model_type: 'heuristic_fallback',
      features_used: []
    };
  }
};

/**
 * Cálculo simple de fallback si ML service no está disponible
 */
function calculateSimpleAttendancePrediction(eventData) {
  // Regla simple: asistencia ≈ uniqueVisitors * 1.5 o viewCount * 0.8
  const basePrediction = (eventData.uniqueVisitors || 0) * 1.5 || (eventData.viewCount || 0) * 0.8 || 35;
  
  // Ajustar por hora del día
  const hour = eventData.hour || 12;
  let hourMultiplier = 1.0;
  if (hour >= 14 && hour <= 18) {
    hourMultiplier = 1.2; // Horas pico
  } else if (hour < 9 || hour > 19) {
    hourMultiplier = 0.8; // Horas menos populares
  }
  
  return Math.max(5, Math.round(basePrediction * hourMultiplier));
}

/**
 * Predecir demanda de movilidad en un edificio/área
 */
export const predictMobilityDemand = async (mobilityData) => {
  try {
    const response = await mlClient.post('/predict/mobility', {
      viewCount: mobilityData.viewCount || 0,
      uniqueVisitors: mobilityData.uniqueVisitors || 0,
      dayOfWeek: mobilityData.dayOfWeek,
      hour: mobilityData.hour,
      peakHour: mobilityData.peakHour,
      eventsCount: mobilityData.eventsCount || 0,
      averageViewDuration: mobilityData.averageViewDuration || 0,
      peakVisits: mobilityData.peakVisits,
      // Historial para el modelo de día siguiente (etiquetado v3); los indefinidos no se envían
      buildingId: mobilityData.buildingId,
      viewsMa7: mobilityData.viewsMa7,
      viewsLastWeek: mobilityData.viewsLastWeek,
      targetDayOfWeek: mobilityData.targetDayOfWeek,
      targetEventsCount: mobilityData.targetEventsCount,
      date_time: mobilityData.date_time
    });

    return response.data;
  } catch (error) {
    console.error('Error en predicción de movilidad ML:', error.message);
    
    // Fallback si ML service no está disponible o falla
    console.log('⚠️  ML Service error, usando cálculo de movilidad de fallback');
    return {
      prediction: calculateSimpleMobilityPrediction(mobilityData),
      confidence: 0.7,
      model_type: 'heuristic_fallback',
      features_used: []
    };
  }
};

/**
 * Cálculo simple de fallback para movilidad
 */
function calculateSimpleMobilityPrediction(mobilityData) {
  const baseDemand = ((mobilityData.uniqueVisitors || 0) * (1 + (mobilityData.eventsCount || 0) * 0.5)) || ((mobilityData.viewCount || 0) * 0.6) || 45;
  const hour = mobilityData.hour || 12;
  
  let hourMultiplier = 1.0;
  if (hour >= 10 && hour <= 16) {
    hourMultiplier = 1.3; // Horas pico de movilidad
  } else if (hour < 8 || hour > 19) {
    hourMultiplier = 0.7; // Horas de baja movilidad
  }
  
  return Math.max(10, Math.round(baseDemand * hourMultiplier));
}

/**
 * Predecir nivel de saturación (Normal, Baja, Media, Alta)
 */
export const predictSaturation = async (saturationData) => {
  try {
    const response = await mlClient.post('/predict/saturation', {
      viewCount: saturationData.viewCount || 0,
      uniqueVisitors: saturationData.uniqueVisitors || 0,
      dayOfWeek: saturationData.dayOfWeek,
      hour: saturationData.hour,
      peakVisits: saturationData.peakVisits || 0,
      averageViewDuration: saturationData.averageViewDuration || 0,
      popularityScore: saturationData.popularityScore || 0,
      type: saturationData.type || 0, // 0 = Edificio, 1 = Evento
      // Historial para el modelo de día siguiente (etiquetado v3); los indefinidos no se envían
      buildingId: saturationData.buildingId,
      viewsMa7: saturationData.viewsMa7,
      viewsLastWeek: saturationData.viewsLastWeek,
      targetDayOfWeek: saturationData.targetDayOfWeek,
      targetEventsCount: saturationData.targetEventsCount,
      date_time: saturationData.date_time
    });

    return response.data;
  } catch (error) {
    console.error('Error en predicción de saturación ML:', error.message);
    
    // Fallback si ML service no está disponible o falla
    console.log('⚠️  ML Service error, usando cálculo de saturación de fallback');
    const level = calculateSimpleSaturation(saturationData);
    return {
      saturationLevel: level,
      saturationLabel: getSaturationLabel(level),
      confidence: 0.75,
      model_type: 'heuristic_fallback',
      features_used: []
    };
  }
};

/**
 * Cálculo simple de saturación (fallback)
 */
function calculateSimpleSaturation(saturationData) {
  const uniqueVisitors = saturationData.uniqueVisitors || 0;
  const viewCount = saturationData.viewCount || 0;
  const popularityScore = saturationData.popularityScore || 0;
  const type = saturationData.type || 0; // 0 = Edificio, 1 = Evento
  
  // Umbrales diferentes para edificios y eventos
  if (type === 0) { // Edificio
    if (uniqueVisitors > 150 || viewCount > 300) {
      return 3; // Alta saturación
    } else if (uniqueVisitors > 100 || viewCount > 200) {
      return 2; // Media saturación
    } else if (uniqueVisitors > 50 || viewCount > 100) {
      return 1; // Baja saturación
    }
  } else { // Evento
    if (uniqueVisitors > 100 || viewCount > 200 || popularityScore > 500) {
      return 3; // Alta saturación
    } else if (uniqueVisitors > 60 || viewCount > 120 || popularityScore > 300) {
      return 2; // Media saturación
    } else if (uniqueVisitors > 30 || viewCount > 60 || popularityScore > 150) {
      return 1; // Baja saturación
    }
  }
  
  return 0; // Normal
}

/**
 * Obtener etiqueta de saturación
 */
function getSaturationLabel(level) {
  const labels = { 0: 'Normal', 1: 'Baja', 2: 'Media', 3: 'Alta' };
  return labels[level] || 'Normal';
}

/**
 * Verificar si el ML service está disponible
 */
export const checkMLServiceHealth = async () => {
  try {
    const response = await mlClient.get('/health');
    return {
      available: true,
      modelsLoaded: response.data.models_loaded || {},
      ...response.data
    };
  } catch (error) {
    return {
      available: false,
      error: error.message
    };
  }
};


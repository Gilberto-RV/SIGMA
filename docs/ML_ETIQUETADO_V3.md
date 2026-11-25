# Etiquetado v3 de los modelos de movilidad y saturación

Tarea ML1 de `docs/PLAN_DE_DESARROLLO.md` (Fase 5). Código: `backend/ml-service/labeling.py`, pruebas en `backend/ml-service/tests/test_labeling.py`.

## Problema anterior

Las etiquetas se calculaban con una fórmula fija sobre las mismas variables que recibía el modelo:

| Modelo | Fórmula anterior | Umbrales |
| --- | --- | --- |
| Demanda de movilidad | D = 0.4·vistas + 0.3·visitantes + 10·eventos | Alta > 100, Media > 50 |
| Saturación | S = 0.3·vistas + 0.2·visitantes + 0.5·visitas pico | Alta > 150, Media > 100, Baja > 50 |

El clasificador solo aprendía a reproducir la fórmula, por eso su exactitud era de 96 a 99 %. Además, el extractor contaba los eventos con campos que no existen (`building`, `date` en lugar de `building_assigned`, `date_time`), así que el número de eventos siempre era 0.

## Cambio

1. **Objetivo del día siguiente.** Con lo observado hasta hoy se predice el nivel de mañana.
2. **Umbrales relativos a cada edificio.**
   - Demanda: tercios del historial de vistas diarias de cada edificio.
   - Saturación: percentiles 50, 75 y 90 de las visitas en la hora pico.
   - Se calculan solo con el periodo de entrenamiento. Un edificio con menos de 14 días usa los umbrales globales.
3. **Variables sin fuga de información.** Todas son relativas al promedio histórico del edificio:
   - vistas, visitantes y visitas pico de hoy;
   - promedio móvil de 7 días;
   - vistas del mismo día de la semana anterior;
   - día de la semana que se predice;
   - eventos programados para ese día;
   - duración promedio.
4. **Validación temporal.** Se entrena antes de la fecha de corte y se prueba después; se descartan los días de entrenamiento cuyo objetivo cae en el periodo de prueba.
5. **Línea base.** El modelo se compara contra la persistencia: "mañana tendrá el mismo nivel que hoy".
6. **Trazabilidad.** El generador marca sus registros con `metadata.synthetic = true`. `/model/info` informa el periodo, la fecha de corte, los registros, las métricas, la línea base y el origen de los datos (`synthetic_tagged` y `untagged`).

El backend envía al servicio el historial del edificio (`buildNextDayFeatures` en `mlPredictionController.js`). Si falta un dato, el servicio usa un valor neutro. La respuesta incluye `horizon: "dia_siguiente"` y, en movilidad, `level`.

## Resultados (25 de noviembre de 2026)

Base del sistema en MongoDB Atlas: 1,586 días-edificio de 13 edificios, del 28 de octubre de 2025 al 25 de agosto de 2026, con corte el 2 de agosto de 2026 (1,248 de entrenamiento y 299 de prueba). Esos registros los generó `generateFakeBigData.js` antes de que existiera la marca `metadata.synthetic`, por eso `/model/info` los reporta como `untagged`.

| Modelo | Exactitud | Exactitud balanceada | F1 macro | F1 macro de la línea base |
| --- | --- | --- | --- | --- |
| Demanda de movilidad | 0.488 | 0.396 | 0.389 | 0.354 |
| Saturación | 0.589 | 0.424 | 0.385 | 0.410 |

Una segunda corrida con 121 días recién generados en una base en memoria dio un F1 macro de 0.409 en movilidad (línea base 0.413) y de 0.324 en saturación (línea base 0.247).

El generador produce variaciones diarias casi aleatorias, salvo que el fin de semana tiene menos actividad. Por eso ni el modelo ni la línea base pueden anticipar mucho, y los valores son bajos. La prueba `test_model_beats_persistence_on_weekly_pattern` comprueba que el modelo sí supera a la línea base cuando existe un patrón semanal. Las métricas útiles saldrán al reentrenar con registros reales de uso (tarea ML2).

## Escenario simulado de semestre (`campus_scenario.py`)

Es un simulador propio, independiente de `generateFakeBigData.js`, que reproduce la estructura esperada de un semestre en el ITA. Sus supuestos están en el encabezado del script:

- repunte de búsquedas de los alumnos de nuevo ingreso durante las tres primeras semanas (x2.2 que decae a x1.0);
- clases entre semana y fines de semana tranquilos;
- días inhábiles y semanas de parciales;
- eventos programados que elevan la demanda ese día y el anterior;
- inercia de un día a otro.

Cubre 13 edificios del 17 de agosto al 18 de diciembre de 2026 (1,612 días-edificio). Todos los registros se marcan como sintéticos.

F1 macro en 6 corridas con semillas distintas (corte alrededor del 24 de noviembre):

| Modelo | Modelo, promedio (rango) | Línea base, promedio (rango) |
| --- | --- | --- |
| Demanda de movilidad | 0.77 (0.72–0.81) | 0.55 (0.54–0.57) |
| Saturación | 0.40 (0.34–0.43) | 0.36 (0.32–0.40) |

Cuando los datos tienen estructura de semestre, el modelo de demanda supera ampliamente a la persistencia. El de saturación mejora poco porque, en el escenario, la proporción de visitas en la hora pico varía al azar cada día. Para reproducirlo: `venv\Scripts\python campus_scenario.py`.

## Cómo reentrenar

```powershell
cd backend/ml-service
venv\Scripts\python train_all_models.py
venv\Scripts\python -m pytest -q tests
```

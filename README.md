# Lab Shift Planner

Aplicación web (Streamlit) para planificación operativa de laboratorio con foco en SLA 72h, activación condicional de noche y propuesta de cuadrante por persona/turno.

## Funcionalidad implementada

- Carga de 3 archivos Excel:
  1. tareas
  2. personal y formación
  3. recursos
- Escalado de carga desde una tanda base.
- Evaluación de viabilidad con 2 turnos (06-14 y 14-22).
- Activación de noche (22-06) solo si no alcanza la capacidad diurna.
- Plan de sábado (2 turnos) si evita activar noche.
- Propuesta de cuadrante por persona y turno.
- Detección de perfiles críticos ICP/BK (único habilitado por tarea).
- Detección básica de cuellos de botella de persona y equipo.
- Explicación ejecutiva resumida.

## Supuestos de columnas

La app normaliza nombres de columnas (minúsculas, con `_`):

### Excel tareas
- `tarea`
- `duracion`
- `dependencias` o `dependencia` (opcional)
- `matriz` (`vegetal`, `agua_ss`, `ambas`)

### Excel personal y formación
- `nombre`
- `tareas_habilitadas` (CSV, opcional)
- `matriz` (opcional, por defecto `ambas`)

### Excel recursos
- `tarea`
- `requiere_persona` / `requiere_equipo` / `requiere_ambos`
- `equipo_asociado` (opcional)
- `capacidad_equipo` o `capacidad_del_equipo` (opcional)

## Reglas de negocio cubiertas

- Turnos base: mañana y tarde.
- Noche solo si es necesaria por capacidad.
- Sábado opcional como alternativa a noche.
- Restricción de descanso implementada:
  - no se asigna noche a quien hizo tarde inmediatamente antes,
  - no se asigna mañana a quien hizo noche inmediatamente antes.

## Ejecución local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Nota

El motor de asignación es heurístico y prioriza explicabilidad operativa. Puede extenderse a optimización matemática (MILP/CP-SAT) para máxima exactitud en escenarios complejos.

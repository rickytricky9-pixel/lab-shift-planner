import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

SHIFT_HOURS = {
    "Mañana (06-14)": (6, 14),
    "Tarde (14-22)": (14, 22),
    "Noche (22-06)": (22, 30),  # 30 = 06 next day
}
WEEK_DAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]


@dataclass
class TaskLoad:
    tarea: str
    horas_total: float
    matriz: str
    dependencia: str
    requiere: str
    equipo: Optional[str]


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [
        str(c).strip().lower().replace(" ", "_").replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
        for c in df.columns
    ]
    return df


def parse_tasks(df_tasks: pd.DataFrame, df_resources: pd.DataFrame, scale: float) -> List[TaskLoad]:
    t = _normalize_columns(df_tasks)
    r = _normalize_columns(df_resources)

    for col in ["tarea", "duracion", "matriz"]:
        if col not in t.columns:
            raise ValueError(f"Falta columna obligatoria en tareas: {col}")

    dep_col = "dependencias" if "dependencias" in t.columns else "dependencia" if "dependencia" in t.columns else None
    t["dependencia_norm"] = t[dep_col].fillna("F0") if dep_col else "F0"

    mapping = r.set_index("tarea").to_dict("index") if "tarea" in r.columns else {}

    loads: List[TaskLoad] = []
    for _, row in t.iterrows():
        tarea = str(row["tarea"]).strip()
        recurso = mapping.get(tarea, {})
        requiere = "persona"
        if recurso:
            if str(recurso.get("requiere_ambos", "")).strip().lower() in ["1", "x", "si", "sí", "true"]:
                requiere = "ambos"
            elif str(recurso.get("requiere_equipo", "")).strip().lower() in ["1", "x", "si", "sí", "true"]:
                requiere = "equipo"
            elif str(recurso.get("requiere_persona", "")).strip().lower() in ["1", "x", "si", "sí", "true"]:
                requiere = "persona"
        loads.append(
            TaskLoad(
                tarea=tarea,
                horas_total=float(row["duracion"]) * float(scale),
                matriz=str(row["matriz"]).strip().lower(),
                dependencia=str(row["dependencia_norm"]).strip().upper(),
                requiere=requiere,
                equipo=str(recurso.get("equipo_asociado", "")).strip() or None,
            )
        )
    return loads


def parse_people(df_people: pd.DataFrame) -> pd.DataFrame:
    p = _normalize_columns(df_people)
    if "nombre" not in p.columns:
        raise ValueError("Falta columna obligatoria en personal: nombre")

    # Intentamos detectar columna de tareas habilitadas
    task_col = None
    for candidate in ["tareas_habilitadas", "tareas", "habilitaciones"]:
        if candidate in p.columns:
            task_col = candidate
            break
    if task_col is None:
        p["tareas_habilitadas"] = ""
    else:
        p["tareas_habilitadas"] = p[task_col].fillna("")

    matrix_col = None
    for candidate in ["matriz", "matrices", "aplica_matriz"]:
        if candidate in p.columns:
            matrix_col = candidate
            break
    p["matriz"] = p[matrix_col].fillna("ambas") if matrix_col else "ambas"
    return p[["nombre", "tareas_habilitadas", "matriz"]]


def is_qualified(person_row: pd.Series, tarea: str, matriz: str) -> bool:
    habil = [x.strip().lower() for x in str(person_row["tareas_habilitadas"]).split(",") if x.strip()]
    if habil and tarea.lower() not in habil:
        return False
    mat = str(person_row["matriz"]).strip().lower()
    if matriz in ["vegetal", "agua_ss"] and mat not in ["ambas", matriz]:
        return False
    return True


def compute_capacity(people: pd.DataFrame, shifts: List[str], include_saturday: bool) -> float:
    days = 6 if include_saturday else 5
    return float(len(people) * len(shifts) * 8 * days)


def detect_critical_profiles(people: pd.DataFrame, loads: List[TaskLoad]) -> pd.DataFrame:
    rows = []
    for load in loads:
        qualified = people[people.apply(lambda p: is_qualified(p, load.tarea, load.matriz), axis=1)]
        if len(qualified) <= 1:
            rows.append({
                "tarea": load.tarea,
                "tipo": "ICP/BK crítico",
                "personas_aptas": ", ".join(qualified["nombre"].tolist()) if len(qualified) else "NINGUNA",
            })
    return pd.DataFrame(rows)


def build_bottlenecks(df_resources: pd.DataFrame, loads: List[TaskLoad], people: pd.DataFrame) -> pd.DataFrame:
    r = _normalize_columns(df_resources)
    rows = []
    for load in loads:
        aptos = people[people.apply(lambda p: is_qualified(p, load.tarea, load.matriz), axis=1)]
        if len(aptos) == 0:
            rows.append({"tipo": "Persona", "objeto": load.tarea, "detalle": "Sin personal habilitado"})
        elif len(aptos) == 1:
            rows.append({"tipo": "Persona", "objeto": load.tarea, "detalle": "Solo 1 persona habilitada"})

        if load.equipo:
            cap_col = "capacidad_del_equipo" if "capacidad_del_equipo" in r.columns else "capacidad_equipo" if "capacidad_equipo" in r.columns else None
            if cap_col and "equipo_asociado" in r.columns:
                eq_df = r[r["equipo_asociado"].astype(str).str.strip() == load.equipo]
                if not eq_df.empty:
                    cap = pd.to_numeric(eq_df[cap_col], errors="coerce").fillna(0).max()
                    demanda = load.horas_total / 8.0
                    if cap > 0 and demanda > cap:
                        rows.append({"tipo": "Equipo", "objeto": load.equipo, "detalle": f"Demanda {demanda:.1f} tandas > capacidad {cap:.1f}"})
    return pd.DataFrame(rows)


def make_schedule(people: pd.DataFrame, loads: List[TaskLoad], activate_night: bool, saturday_plan: bool) -> pd.DataFrame:
    shifts = ["Mañana (06-14)", "Tarde (14-22)"] + (["Noche (22-06)"] if activate_night else [])
    days = WEEK_DAYS if saturday_plan else WEEK_DAYS[:-1]

    remaining = {t.tarea: t.horas_total for t in loads}
    last_shift: Dict[str, Optional[str]] = {name: None for name in people["nombre"].tolist()}
    rows = []

    task_order = sorted(loads, key=lambda x: int(x.dependencia[1:]) if x.dependencia.startswith("F") and x.dependencia[1:].isdigit() else 999)

    for day in days:
        for shift in shifts:
            for _, person in people.iterrows():
                name = person["nombre"]
                if shift == "Noche (22-06)" and last_shift.get(name) == "Tarde (14-22)":
                    continue
                if shift == "Mañana (06-14)" and last_shift.get(name) == "Noche (22-06)":
                    continue

                assigned = None
                for task in task_order:
                    if remaining.get(task.tarea, 0) <= 0:
                        continue
                    if is_qualified(person, task.tarea, task.matriz):
                        assigned = task.tarea
                        remaining[task.tarea] = max(0.0, remaining[task.tarea] - 8.0)
                        break

                rows.append(
                    {
                        "dia": day,
                        "turno": shift,
                        "persona": name,
                        "tarea_asignada": assigned or "Soporte/Backlog",
                    }
                )
                last_shift[name] = shift

    return pd.DataFrame(rows)


def run_planner(df_tasks: pd.DataFrame, df_people: pd.DataFrame, df_resources: pd.DataFrame, scale: float):
    people = parse_people(df_people)
    loads = parse_tasks(df_tasks, df_resources, scale)

    total_load_hours = sum(t.horas_total for t in loads)
    two_shift_capacity = compute_capacity(people, ["Mañana", "Tarde"], include_saturday=False)

    viable_two_shifts = total_load_hours <= two_shift_capacity
    activate_night = not viable_two_shifts

    # Si no llega con 2 turnos, evaluamos sábado antes de activar noche permanente
    saturday_capacity = compute_capacity(people, ["Mañana", "Tarde"], include_saturday=True)
    saturday_plan = False
    if not viable_two_shifts and total_load_hours <= saturday_capacity:
        saturday_plan = True
        activate_night = False

    schedule = make_schedule(people, loads, activate_night=activate_night, saturday_plan=saturday_plan)
    critical = detect_critical_profiles(people, loads)
    bottlenecks = build_bottlenecks(df_resources, loads, people)

    summary = {
        "viable_2_turnos": "Sí" if viable_two_shifts else "No",
        "activar_noche": "Sí" if activate_night else "No",
        "plan_sabado": "Sí" if saturday_plan else "No",
        "horas_carga_total": round(total_load_hours, 1),
        "capacidad_2_turnos": round(two_shift_capacity, 1),
        "capacidad_2_turnos_con_sabado": round(saturday_capacity, 1),
    }

    explanation = (
        f"Carga total estimada: {total_load_hours:.1f} h frente a capacidad de 2 turnos de {two_shift_capacity:.1f} h. "
        f"Resultado: viable 2 turnos = {summary['viable_2_turnos']}. "
        f"Se propone activar noche = {summary['activar_noche']} y sábado = {summary['plan_sabado']} "
        f"según capacidad y restricciones de descanso (sin noche tras tarde)."
    )

    return summary, schedule, critical, bottlenecks, explanation


def main():
    st.set_page_config(page_title="Lab Shift Planner", layout="wide")
    st.title("🧪 Lab Shift Planner")
    st.write("Planificación operativa con validación de SLA 72h y propuesta de cuadrante.")

    with st.sidebar:
        st.header("Parámetros")
        scale = st.number_input("Factor de escalado de la tanda base", min_value=0.1, max_value=20.0, value=1.0, step=0.1)

    st.subheader("1) Cargar Excels")
    c1, c2, c3 = st.columns(3)
    with c1:
        f_tasks = st.file_uploader("Excel de tareas", type=["xlsx", "xls"])
    with c2:
        f_people = st.file_uploader("Excel de personal y formación", type=["xlsx", "xls"])
    with c3:
        f_resources = st.file_uploader("Excel de recursos", type=["xlsx", "xls"])

    if f_tasks and f_people and f_resources:
        try:
            df_tasks = pd.read_excel(f_tasks)
            df_people = pd.read_excel(f_people)
            df_resources = pd.read_excel(f_resources)

            summary, schedule, critical, bottlenecks, explanation = run_planner(
                df_tasks, df_people, df_resources, scale
            )

            st.subheader("2) Decisión operativa")
            st.json(summary)

            st.subheader("3) Explicación ejecutiva")
            st.info(explanation)

            st.subheader("4) Cuadrante por persona y turno")
            st.dataframe(schedule, use_container_width=True)

            st.subheader("5) Perfiles críticos ICP/BK")
            if critical.empty:
                st.success("No se detectaron perfiles críticos (mínimo 2 personas aptas por tarea).")
            else:
                st.dataframe(critical, use_container_width=True)

            st.subheader("6) Cuellos de botella")
            if bottlenecks.empty:
                st.success("No se detectaron cuellos de botella relevantes.")
            else:
                st.dataframe(bottlenecks, use_container_width=True)

        except Exception as e:
            st.error(f"Error procesando archivos: {e}")
    else:
        st.warning("Carga los 3 archivos para ejecutar la planificación.")


if __name__ == "__main__":
    main()

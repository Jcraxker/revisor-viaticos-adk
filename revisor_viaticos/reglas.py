"""Reglas de negocio deterministas para solicitudes de viáticos (datos ficticios).

Ninguna función de este módulo usa un LLM: reciben una solicitud y devuelven un
resultado verificable. Los agentes solo las invocan y explican lo que devuelven.
"""

import json
import os
from datetime import date
from pathlib import Path

TOPE_DIARIO_Q = 150.0
TARIFA_KM_Q = 1.75
UMBRAL_CONFIRMACION_Q = 500.0
TRANSPORTES = {"propio", "bus", "moto"}
CAMPOS_OBLIGATORIOS = ("id", "colaborador", "fecha", "comunidad", "transporte", "monto_q")

DATASET = Path(__file__).resolve().parent.parent / "data" / "solicitudes.json"


def fecha_referencia() -> date:
    """Fecha que define el corte activo. Fija por defecto para que tests y eval sean reproducibles."""
    return date.fromisoformat(os.getenv("FECHA_REFERENCIA", "2026-12-02"))


def cargar_solicitudes(ruta: Path = DATASET) -> list[dict]:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def buscar_solicitud(solicitud_id: str, solicitudes: list[dict] | None = None) -> dict | None:
    solicitudes = cargar_solicitudes() if solicitudes is None else solicitudes
    objetivo = solicitud_id.strip().upper()
    return next((s for s in solicitudes if s.get("id", "").upper() == objetivo), None)


def corte_activo(ref: date) -> tuple[date, date]:
    """Corte del 16 de un mes al 15 del siguiente que contiene a `ref`."""
    if ref.day >= 16:
        inicio = ref.replace(day=16)
        anio, mes = (ref.year + 1, 1) if ref.month == 12 else (ref.year, ref.month + 1)
        fin = date(anio, mes, 15)
    else:
        anio, mes = (ref.year - 1, 12) if ref.month == 1 else (ref.year, ref.month - 1)
        inicio = date(anio, mes, 16)
        fin = ref.replace(day=15)
    return inicio, fin


def _numero(valor) -> float | None:
    if isinstance(valor, bool):
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def validar_campos(solicitud: dict) -> dict:
    faltantes = [c for c in CAMPOS_OBLIGATORIOS if solicitud.get(c) in (None, "")]
    if faltantes:
        return {"regla": "campos", "ok": False, "motivo": f"Faltan campos obligatorios: {', '.join(faltantes)}."}
    if solicitud["transporte"] not in TRANSPORTES:
        return {"regla": "campos", "ok": False, "motivo": f"Transporte no válido: {solicitud['transporte']}."}
    monto = _numero(solicitud["monto_q"])
    if monto is None or monto <= 0:
        return {"regla": "campos", "ok": False, "motivo": "El monto debe ser un número positivo."}
    km = _numero(solicitud.get("km", 0))
    if km is None or km < 0:
        return {"regla": "campos", "ok": False, "motivo": "El kilometraje no puede ser negativo."}
    return {"regla": "campos", "ok": True, "motivo": "Campos completos y montos válidos."}


def validar_corte(solicitud: dict, ref: date | None = None) -> dict:
    inicio, fin = corte_activo(ref or fecha_referencia())
    try:
        fecha = date.fromisoformat(str(solicitud.get("fecha", "")))
    except ValueError:
        return {"regla": "corte", "ok": False, "motivo": "Fecha con formato inválido (se espera AAAA-MM-DD)."}
    ok = inicio <= fecha <= fin
    motivo = (
        f"La fecha {fecha} está dentro del corte {inicio} a {fin}."
        if ok
        else f"La fecha {fecha} está fuera del corte activo {inicio} a {fin}."
    )
    return {"regla": "corte", "ok": ok, "motivo": motivo, "corte_inicio": str(inicio), "corte_fin": str(fin)}


def calcular_total(solicitud: dict) -> dict:
    monto = _numero(solicitud.get("monto_q")) or 0.0
    km = _numero(solicitud.get("km", 0)) or 0.0
    reembolso_km = round(km * TARIFA_KM_Q, 2) if solicitud.get("transporte") == "propio" else 0.0
    return {"monto_q": monto, "reembolso_km_q": reembolso_km, "total_q": round(monto + reembolso_km, 2)}


def validar_tope(solicitud: dict) -> dict:
    totales = calcular_total(solicitud)
    km = _numero(solicitud.get("km", 0)) or 0.0
    if totales["monto_q"] > TOPE_DIARIO_Q:
        return {"regla": "tope", "ok": False, **totales,
                "motivo": f"El monto Q{totales['monto_q']:.2f} supera el tope diario de Q{TOPE_DIARIO_Q:.2f}."}
    if km > 0 and solicitud.get("transporte") != "propio":
        return {"regla": "tope", "ok": False, **totales,
                "motivo": f"Se reportan {km:g} km con transporte '{solicitud.get('transporte')}'; "
                          "el kilometraje solo aplica a transporte propio."}
    return {"regla": "tope", "ok": True, **totales,
            "motivo": f"Monto dentro del tope; total Q{totales['total_q']:.2f} "
                      f"(incluye Q{totales['reembolso_km_q']:.2f} por kilometraje)."}


def detectar_duplicado(solicitud: dict, historial: list[dict] | None = None) -> dict:
    """Compara solo contra solicitudes recibidas antes (la original no se marca como duplicada)."""
    historial = cargar_solicitudes() if historial is None else historial
    ids = [s.get("id") for s in historial]
    if solicitud.get("id") in ids:
        historial = historial[: ids.index(solicitud.get("id"))]
    duplicados = [
        s["id"] for s in historial
        if s.get("id") != solicitud.get("id")
        and s.get("colaborador") and s.get("colaborador") == solicitud.get("colaborador")
        and s.get("fecha") == solicitud.get("fecha")
    ]
    if duplicados:
        return {"regla": "duplicado", "ok": False, "duplicado_de": duplicados,
                "motivo": f"Posible duplicado: mismo colaborador y fecha que {', '.join(duplicados)}."}
    return {"regla": "duplicado", "ok": True, "duplicado_de": [], "motivo": "Sin solicitudes duplicadas."}


def marcar_monto_alto(solicitud: dict) -> dict:
    total = calcular_total(solicitud)["total_q"]
    alto = total > UMBRAL_CONFIRMACION_Q
    motivo = (
        f"Total Q{total:.2f} supera Q{UMBRAL_CONFIRMACION_Q:.2f}: requiere confirmación humana."
        if alto
        else f"Total Q{total:.2f} no requiere confirmación humana."
    )
    return {"regla": "monto_alto", "ok": not alto, "requiere_confirmacion": alto, "total_q": total, "motivo": motivo}


def decidir(resultados: dict[str, dict]) -> dict:
    """Combina los resultados de las reglas en una decisión. Rechazo > confirmación > aprobación."""
    bloqueantes = ("campos", "corte", "tope")
    faltantes = [r for r in (*bloqueantes, "duplicado", "monto_alto") if r not in resultados]
    if faltantes:
        return {"decision": "incompleta", "motivos": [f"No se ejecutaron las reglas: {', '.join(faltantes)}."]}

    rechazos = [resultados[r]["motivo"] for r in bloqueantes if not resultados[r]["ok"]]
    if rechazos:
        return {"decision": "rechazada", "motivos": rechazos}

    revisiones = [resultados[r]["motivo"] for r in ("duplicado", "monto_alto") if not resultados[r]["ok"]]
    if revisiones:
        return {"decision": "requiere_confirmacion", "motivos": revisiones}

    return {"decision": "aprobada", "motivos": ["Cumple todas las reglas."]}


def evaluar(solicitud: dict, historial: list[dict] | None = None, ref: date | None = None) -> dict:
    """Ejecuta todas las reglas sin LLM. Sirve de oráculo para tests y evaluación."""
    resultados = {
        "campos": validar_campos(solicitud),
        "corte": validar_corte(solicitud, ref),
        "tope": validar_tope(solicitud),
        "duplicado": detectar_duplicado(solicitud, historial),
        "monto_alto": marcar_monto_alto(solicitud),
    }
    return {"resultados": resultados, **decidir(resultados)}

"""Revisor de viáticos: los agentes proponen; las reglas y una persona deciden."""

import json
import os
import re

from google.adk import Agent, Context, Event, Workflow
from google.adk.apps import App
from google.adk.events import RequestInput
from google.genai import types
from pydantic import BaseModel, Field

from . import reglas, tools
from .governance import GobernanzaPlugin, auditar

MODEL = os.getenv("REVISOR_MODEL", "gemini-flash-latest")
PATRON_ID = re.compile(r"\bS-\d{3}\b", re.IGNORECASE)

# temperature 0: proceso de cumplimiento, no creativo. Reintentos con backoff ante cuota (429) o saturación (503).
CONFIG_MODELO = types.GenerateContentConfig(
    temperature=0,
    http_options=types.HttpOptions(
        retry_options=types.HttpRetryOptions(
            attempts=6, initial_delay=5, max_delay=60, exp_base=2, http_status_codes=[429, 503]
        ),
    ),
)


def _texto(node_input) -> str:
    if isinstance(node_input, types.Content):
        return " ".join(p.text for p in node_input.parts or [] if p.text)
    return str(node_input or "")


def _extraer_solicitud(texto: str) -> dict | None:
    inicio, fin = texto.find("{"), texto.rfind("}")
    if inicio != -1 and fin > inicio:
        try:
            datos = json.loads(texto[inicio : fin + 1])
            if isinstance(datos, dict) and datos.get("id"):
                datos["id"] = str(datos["id"]).strip().upper()
                return datos
        except json.JSONDecodeError:
            pass
    coincidencia = PATRON_ID.search(texto)
    return reglas.buscar_solicitud(coincidencia.group(0)) if coincidencia else None


def recibir_solicitud(ctx: Context, node_input):
    """Coordinador: identifica la solicitud y la deja en el estado. No usa LLM."""
    solicitud = _extraer_solicitud(_texto(node_input))
    ctx.state["resultados"] = {}
    ctx.state["decision"] = {}
    if solicitud is None:
        auditar(None, "coordinador", None, "sin_solicitud", None, "Mensaje sin ID ni JSON de solicitud.")
        return Event(
            route="no_encontrada",
            message="No encontré una solicitud válida. Envía un ID (por ejemplo S-001) o la solicitud en JSON.",
        )
    ctx.state["solicitud"] = solicitud
    ctx.state["solicitud_id"] = solicitud["id"]
    return Event(route="revisar", output=f"Revisar la solicitud {solicitud['id']}.")


def decidir(ctx: Context, node_input):
    """Decisión final calculada en código a partir de lo que devolvieron las herramientas."""
    resultados = ctx.state.get("resultados") or {}
    decision = reglas.decidir(resultados)
    solicitud = ctx.state.get("solicitud") or {}
    resumen = {
        "solicitud_id": solicitud.get("id"),
        "colaborador": solicitud.get("colaborador"),
        **decision,
        **reglas.calcular_total(solicitud),
    }
    ctx.state["decision"] = resumen
    auditar(resumen["solicitud_id"], "coordinador", "reglas.decidir", decision["decision"],
            decision["decision"], " ".join(decision["motivos"]))
    ctx.state["resumen"] = json.dumps(resumen, ensure_ascii=False)
    ruta = "confirmar" if decision["decision"] == "requiere_confirmacion" else "explicar"
    return Event(route=ruta, output=resumen)


class ConfirmacionSupervisor(BaseModel):
    decision: str = Field(description="'aprobar' o 'rechazar'")
    comentario: str = Field(default="", description="Justificación opcional")


def pedir_confirmacion(node_input):
    """Pausa el flujo hasta que una persona responsable apruebe o rechace. No usa LLM."""
    resumen = node_input if isinstance(node_input, dict) else {}
    yield RequestInput(
        message=(
            f"La solicitud {resumen.get('solicitud_id')} por Q{resumen.get('total_q', 0):.2f} requiere confirmación "
            f"humana: {' '.join(resumen.get('motivos', []))} Responde 'aprobar' o 'rechazar'."
        ),
        payload=resumen,
        response_schema=ConfirmacionSupervisor,
    )


def aplicar_confirmacion(ctx: Context, node_input):
    """Aplica la respuesta humana. Cualquier respuesta que no sea un 'aprobar' claro se rechaza."""
    texto = node_input if isinstance(node_input, str) else json.dumps(node_input, ensure_ascii=False)
    texto = texto.lower()
    aprobada = "aprobar" in texto and "rechazar" not in texto
    resumen = dict(ctx.state.get("decision") or {})
    resumen["decision_reglas"] = resumen.get("decision")
    resumen["decision"] = "aprobada" if aprobada else "rechazada"
    resumen["decidido_por"] = "supervisor (humano)"
    resumen["motivos"] = list(resumen.get("motivos", [])) + [
        "Aprobada por el supervisor." if aprobada else "Rechazada por el supervisor."
    ]
    ctx.state["decision"] = resumen
    ctx.state["resumen"] = json.dumps(resumen, ensure_ascii=False)
    auditar(resumen.get("solicitud_id"), "supervisor (humano)", "confirmacion", resumen["decision"],
            resumen["decision"], f"Respuesta del supervisor: {texto[:200]}")
    return Event(output=resumen)


validador = Agent(
    name="validador",
    model=MODEL,
    generate_content_config=CONFIG_MODELO,
    description="Valida campos, corte y tope de una solicitud de viáticos.",
    instruction=(
        "Eres el validador de solicitudes de viáticos. La solicitud en revisión es {solicitud_id}. "
        "Llama SIEMPRE a validar_campos, validar_corte y validar_tope con ese ID. "
        "Después resume en una línea por herramienta lo que devolvió. No calcules ni inventes cifras; "
        "no decides si se aprueba."
    ),
    tools=[tools.validar_campos, tools.validar_corte, tools.validar_tope],
)

riesgo = Agent(
    name="riesgo",
    model=MODEL,
    generate_content_config=CONFIG_MODELO,
    description="Detecta duplicados y montos que requieren confirmación humana.",
    instruction=(
        "Eres el analista de riesgo de solicitudes de viáticos. La solicitud en revisión es {solicitud_id}. "
        "Llama SIEMPRE a detectar_duplicado y marcar_monto_alto con ese ID. "
        "Después resume en una línea por herramienta lo que devolvió. No calcules ni inventes cifras; "
        "no decides si se aprueba."
    ),
    tools=[tools.detectar_duplicado, tools.marcar_monto_alto],
)

redactor = Agent(
    name="redactor",
    model=MODEL,
    generate_content_config=CONFIG_MODELO,
    description="Explica la decisión final en español claro.",
    instruction=(
        "Eres el redactor. La decisión ya fue tomada por las reglas; tu trabajo es explicarla al "
        "colaborador en español claro y breve (máximo 5 líneas).\n"
        "Datos oficiales (JSON): {resumen}\n"
        "Empieza con 'Decisión: <decision>' usando exactamente el valor del campo decision. "
        "Usa solo las cifras y motivos de los datos oficiales; no inventes ni recalcules nada. "
        "Si los datos incluyen decidido_por, menciona que la decisión final la tomó una persona responsable."
    ),
)


def sin_solicitud(node_input):
    return None


root_agent = Workflow(
    name="coordinador",
    description="Coordina la revisión de solicitudes de viáticos (datos ficticios).",
    edges=[
        ("START", recibir_solicitud),
        (recibir_solicitud, {"revisar": validador, "no_encontrada": sin_solicitud}),
        (validador, riesgo, decidir),
        (decidir, {"confirmar": pedir_confirmacion, "explicar": redactor}),
        (pedir_confirmacion, aplicar_confirmacion, redactor),
    ],
)

app = App(name="revisor_viaticos", root_agent=root_agent, plugins=[GobernanzaPlugin()])

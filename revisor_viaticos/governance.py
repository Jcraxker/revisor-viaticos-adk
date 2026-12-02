"""Gobernanza: guardrail de datos sensibles y auditoría de cada paso.

El plugin se registra en el App, así aplica a todo el flujo sin depender de que
cada agente recuerde activarlo.
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

AUDIT_PATH = Path(os.getenv("AUDIT_PATH", Path(__file__).resolve().parent.parent / "audit" / "audit.jsonl"))

# DPI guatemalteco: 13 dígitos, a veces escrito 4-5-4 con espacios o guiones.
PATRON_DPI = re.compile(r"(?<!\d)\d{4}[ -]?\d{5}[ -]?\d{4}(?!\d)")
# Tarjeta: 13 a 19 dígitos con separadores opcionales; se confirma con Luhn.
PATRON_TARJETA = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")

MENSAJE_BLOQUEO = (
    "Solicitud bloqueada por gobernanza: el mensaje contiene {tipos}. "
    "No envíes datos personales sensibles; usa solo el ID de la solicitud o sus datos de viático."
)


def _luhn(digitos: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digitos)):
        n = int(d)
        if i % 2 == 1:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def detectar_datos_sensibles(texto: str) -> list[str]:
    """Devuelve los tipos de dato sensible encontrados (nunca el valor)."""
    tipos = []
    for candidato in PATRON_TARJETA.findall(texto or ""):
        digitos = re.sub(r"\D", "", candidato)
        if 13 <= len(digitos) <= 19 and len(digitos) != 13 and _luhn(digitos):
            tipos.append("número de tarjeta")
            break
    if PATRON_DPI.search(texto or ""):
        tipos.append("número de DPI")
    return tipos


def auditar(solicitud_id, agente, herramienta, resultado, decision, motivo) -> dict:
    registro = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "solicitud_id": solicitud_id,
        "agente": agente,
        "herramienta": herramienta,
        "resultado": resultado,
        "decision": decision,
        "motivo": motivo,
    }
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(AUDIT_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    return registro


def _texto(content: types.Content | None) -> str:
    if not content or not content.parts:
        return ""
    return " ".join(p.text for p in content.parts if p.text)


class GobernanzaPlugin(BasePlugin):
    def __init__(self, name: str = "gobernanza"):
        super().__init__(name=name)

    async def before_run_callback(self, *, invocation_context):
        """Guardrail de entrada: corta la ejecución antes de que el texto llegue a cualquier agente."""
        tipos = detectar_datos_sensibles(_texto(invocation_context.user_content))
        if not tipos:
            return None
        motivo = f"Datos sensibles detectados: {', '.join(tipos)}."
        auditar(None, "guardrail", None, "bloqueada", "bloqueada", motivo)
        return types.Content(role="model", parts=[types.Part(text=MENSAJE_BLOQUEO.format(tipos=", ".join(tipos)))])

    async def before_model_callback(self, *, callback_context, llm_request):
        """Defensa en profundidad: ningún prompt con datos sensibles sale hacia el modelo."""
        texto = " ".join(_texto(c) for c in llm_request.contents or [])
        tipos = detectar_datos_sensibles(texto)
        if not tipos:
            return None
        motivo = f"Prompt bloqueado antes del modelo: {', '.join(tipos)}."
        auditar(callback_context.state.get("solicitud_id"), callback_context.agent_name, None,
                "bloqueada", "bloqueada", motivo)
        return LlmResponse(content=types.Content(
            role="model", parts=[types.Part(text=MENSAJE_BLOQUEO.format(tipos=", ".join(tipos)))]))

    async def after_tool_callback(self, *, tool, tool_args, tool_context, result):
        """Registra cada llamada a herramienta con su resultado."""
        if isinstance(result, dict):
            estado = "ok" if result.get("ok") else ("error" if result.get("status") == "error" else "no_cumple")
            motivo = result.get("motivo")
        else:
            estado, motivo = "desconocido", str(result)
        auditar(tool_args.get("solicitud_id"), tool_context.agent_name, tool.name, estado, None, motivo)
        return None

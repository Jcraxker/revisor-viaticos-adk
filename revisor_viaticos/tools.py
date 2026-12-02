"""Herramientas ADK que exponen las reglas a los agentes.

Reciben solo el ID: la solicitud se lee del estado de sesión, así el modelo no
puede alterar montos ni fechas al pasarlos como argumentos. Cada resultado se
guarda en el estado para que el nodo de decisión (código, no LLM) lo use.
"""

from google.adk.tools import ToolContext

from . import reglas


def _ejecutar(regla, solicitud_id: str, tool_context: ToolContext) -> dict:
    solicitud = tool_context.state.get("solicitud")
    if not solicitud or solicitud.get("id", "").upper() != solicitud_id.strip().upper():
        return {"status": "error", "motivo": f"La solicitud {solicitud_id} no es la que está en revisión."}
    resultado = regla(solicitud)
    resultados = dict(tool_context.state.get("resultados") or {})
    resultados[resultado["regla"]] = resultado
    tool_context.state["resultados"] = resultados
    return {"status": "success", **resultado}


def validar_campos(solicitud_id: str, tool_context: ToolContext) -> dict:
    """Verifica campos obligatorios, transporte válido y montos positivos.

    Args:
        solicitud_id: ID de la solicitud en revisión, por ejemplo "S-001".
    """
    return _ejecutar(reglas.validar_campos, solicitud_id, tool_context)


def validar_corte(solicitud_id: str, tool_context: ToolContext) -> dict:
    """Verifica que la fecha esté dentro del corte activo (del 16 de un mes al 15 del siguiente).

    Args:
        solicitud_id: ID de la solicitud en revisión, por ejemplo "S-001".
    """
    return _ejecutar(reglas.validar_corte, solicitud_id, tool_context)


def validar_tope(solicitud_id: str, tool_context: ToolContext) -> dict:
    """Verifica el tope diario de Q150 y que el kilometraje solo se cobre con transporte propio.

    Args:
        solicitud_id: ID de la solicitud en revisión, por ejemplo "S-001".
    """
    return _ejecutar(reglas.validar_tope, solicitud_id, tool_context)


def detectar_duplicado(solicitud_id: str, tool_context: ToolContext) -> dict:
    """Busca solicitudes anteriores del mismo colaborador en la misma fecha.

    Args:
        solicitud_id: ID de la solicitud en revisión, por ejemplo "S-001".
    """
    return _ejecutar(reglas.detectar_duplicado, solicitud_id, tool_context)


def marcar_monto_alto(solicitud_id: str, tool_context: ToolContext) -> dict:
    """Indica si el total (monto + kilometraje) supera Q500 y requiere confirmación humana.

    Args:
        solicitud_id: ID de la solicitud en revisión, por ejemplo "S-001".
    """
    return _ejecutar(reglas.marcar_monto_alto, solicitud_id, tool_context)

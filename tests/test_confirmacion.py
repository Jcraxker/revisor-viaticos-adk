from types import SimpleNamespace

import pytest

from revisor_viaticos import agent, governance


@pytest.fixture(autouse=True)
def audit_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(governance, "AUDIT_PATH", tmp_path / "audit.jsonl")


def _ctx():
    return SimpleNamespace(state={"decision": {"solicitud_id": "S-008", "decision": "requiere_confirmacion",
                                               "motivos": ["Total Q630.00 supera Q500.00."]}})


@pytest.mark.parametrize(
    ("respuesta", "final"),
    [
        ({"decision": "aprobar"}, "aprobada"),
        ({"decision": "rechazar"}, "rechazada"),
        ({"decision": "no sé"}, "rechazada"),
        ({"decision": "aprobar o rechazar"}, "rechazada"),
        ("", "rechazada"),
    ],
)
def test_confirmacion_falla_cerrado(respuesta, final):
    ctx = _ctx()
    agent.aplicar_confirmacion(ctx, respuesta)
    assert ctx.state["decision"]["decision"] == final
    assert ctx.state["decision"]["decision_reglas"] == "requiere_confirmacion"
    assert ctx.state["decision"]["decidido_por"] == "supervisor (humano)"

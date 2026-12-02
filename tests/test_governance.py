import asyncio
import json

import pytest
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from revisor_viaticos import governance


@pytest.fixture
def audit_tmp(tmp_path, monkeypatch):
    ruta = tmp_path / "audit.jsonl"
    monkeypatch.setattr(governance, "AUDIT_PATH", ruta)
    return ruta


@pytest.mark.parametrize("texto", ["mi DPI es 2345678901234", "DPI 2345 67890 1234", "dpi: 2345-67890-1234"])
def test_detecta_dpi(texto):
    assert governance.detectar_datos_sensibles(texto) == ["número de DPI"]


@pytest.mark.parametrize("texto", ["pago con 4111 1111 1111 1111", "tarjeta 4111-1111-1111-1111", "5555555555554444"])
def test_detecta_tarjeta_valida(texto):
    assert "número de tarjeta" in governance.detectar_datos_sensibles(texto)


@pytest.mark.parametrize("texto", ["revisa S-001", "monto Q150 el 2026-11-20, 60 km", "4111 1111 1111 1112",
                                   '{"id": "S-100", "monto_q": 120, "km": 40}'])
def test_no_marca_datos_normales(texto):
    assert governance.detectar_datos_sensibles(texto) == []


def test_auditar_escribe_jsonl(audit_tmp):
    governance.auditar("S-001", "validador", "validar_corte", "ok", None, "dentro del corte")
    registro = json.loads(audit_tmp.read_text(encoding="utf-8").splitlines()[0])
    assert set(registro) == {"timestamp", "solicitud_id", "agente", "herramienta", "resultado", "decision", "motivo"}
    assert registro["solicitud_id"] == "S-001"


def test_guardrail_bloquea_antes_de_cualquier_agente(audit_tmp):
    from revisor_viaticos.agent import app

    async def correr():
        servicio = InMemorySessionService()
        sesion = await servicio.create_session(app_name=app.name, user_id="test")
        runner = Runner(app=app, session_service=servicio)
        mensaje = types.Content(role="user", parts=[types.Part(text="revisa S-001, mi DPI es 2345 67890 1234")])
        return [e async for e in runner.run_async(user_id="test", session_id=sesion.id, new_message=mensaje)]

    eventos = asyncio.run(correr())
    textos = " ".join(p.text for e in eventos if e.content for p in e.content.parts or [] if p.text)
    assert "bloqueada por gobernanza" in textos
    assert "2345" not in textos
    assert not [e for e in eventos if e.author in {"validador", "riesgo", "redactor"}]
    registro = json.loads(audit_tmp.read_text(encoding="utf-8").splitlines()[-1])
    assert registro["decision"] == "bloqueada"
    assert "2345" not in json.dumps(registro)

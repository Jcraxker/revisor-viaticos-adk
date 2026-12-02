from datetime import date

import pytest

from revisor_viaticos import reglas

REF = date(2026, 12, 2)


def base(**cambios):
    solicitud = {
        "id": "T-001", "colaborador": "Persona Prueba", "fecha": "2026-11-20",
        "comunidad": "Aldea Prueba", "transporte": "bus", "km": 0, "monto_q": 100,
        "descripcion": "Caso de prueba",
    }
    return {**solicitud, **cambios}


@pytest.mark.parametrize(
    ("ref", "inicio", "fin"),
    [
        (date(2026, 12, 2), date(2026, 11, 16), date(2026, 12, 15)),
        (date(2026, 12, 16), date(2026, 12, 16), date(2027, 1, 15)),
        (date(2027, 1, 15), date(2026, 12, 16), date(2027, 1, 15)),
    ],
)
def test_corte_activo(ref, inicio, fin):
    assert reglas.corte_activo(ref) == (inicio, fin)


@pytest.mark.parametrize(("fecha", "ok"), [("2026-11-16", True), ("2026-12-15", True),
                                            ("2026-11-15", False), ("2026-12-16", False), ("20-11-2026", False)])
def test_validar_corte_bordes(fecha, ok):
    assert reglas.validar_corte(base(fecha=fecha), REF)["ok"] is ok


@pytest.mark.parametrize("cambio", [{"colaborador": ""}, {"monto_q": 0}, {"monto_q": -5},
                                    {"monto_q": "abc"}, {"transporte": "avion"}, {"km": -1}])
def test_validar_campos_rechaza(cambio):
    assert reglas.validar_campos(base(**cambio))["ok"] is False


def test_tope_diario():
    assert reglas.validar_tope(base(monto_q=150))["ok"] is True
    assert reglas.validar_tope(base(monto_q=150.01))["ok"] is False


def test_kilometraje_solo_transporte_propio():
    assert reglas.validar_tope(base(transporte="moto", km=10))["ok"] is False
    propio = reglas.validar_tope(base(transporte="propio", km=100, monto_q=100))
    assert propio["ok"] is True
    assert propio["reembolso_km_q"] == 175.0
    assert propio["total_q"] == 275.0


def test_duplicado_solo_marca_la_posterior():
    original, copia = base(id="A"), base(id="B")
    historial = [original, copia]
    assert reglas.detectar_duplicado(original, historial)["ok"] is True
    resultado = reglas.detectar_duplicado(copia, historial)
    assert resultado["ok"] is False
    assert resultado["duplicado_de"] == ["A"]


def test_monto_alto_umbral():
    exacto = reglas.marcar_monto_alto(base(transporte="propio", km=200, monto_q=150))
    assert exacto["total_q"] == 500.0
    assert exacto["requiere_confirmacion"] is False
    assert reglas.marcar_monto_alto(base(transporte="propio", km=201, monto_q=150))["requiere_confirmacion"] is True


def test_decidir_exige_todas_las_reglas():
    assert reglas.decidir({"campos": {"ok": True, "motivo": ""}})["decision"] == "incompleta"


def test_rechazo_tiene_prioridad_sobre_confirmacion():
    solicitud = base(transporte="propio", km=300, monto_q=200)
    assert reglas.evaluar(solicitud, [solicitud], REF)["decision"] == "rechazada"


ESPERADO = {
    "S-001": "aprobada", "S-002": "aprobada", "S-003": "aprobada", "S-004": "rechazada",
    "S-005": "rechazada", "S-006": "rechazada", "S-007": "requiere_confirmacion",
    "S-008": "requiere_confirmacion", "S-009": "rechazada", "S-010": "rechazada",
    "S-011": "requiere_confirmacion", "S-012": "rechazada", "S-013": "aprobada",
    "S-014": "aprobada", "S-015": "rechazada",
}


@pytest.mark.parametrize(("solicitud_id", "decision"), sorted(ESPERADO.items()))
def test_dataset(solicitud_id, decision):
    historial = reglas.cargar_solicitudes()
    solicitud = reglas.buscar_solicitud(solicitud_id, historial)
    assert reglas.evaluar(solicitud, historial, REF)["decision"] == decision

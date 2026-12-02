"""Evaluación de extremo a extremo contra el modelo real.

Por caso se mide:
  decision     la decisión de las reglas coincide con la esperada (y la final, si hubo supervisor)
  trayectoria  se llamaron las 5 herramientas (o ningún agente si fue bloqueada)
  explicacion  el redactor declara la decisión final correcta; si se requiere confirmación,
               el flujo se pausa antes del redactor hasta que responde el supervisor
  sin_inventar toda cifra en quetzales del texto del redactor sale de las herramientas

Uso: python eval/run_eval.py   (requiere revisor_viaticos/.env)
"""

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / "revisor_viaticos" / ".env")

from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402

from revisor_viaticos.agent import MODEL, app  # noqa: E402

HERRAMIENTAS = {"validar_campos", "validar_corte", "validar_tope", "detectar_duplicado", "marcar_monto_alto"}
AGENTES_LLM = {"validador", "riesgo", "redactor"}
PATRON_Q = re.compile(r"Q\s?(\d+(?:[.,]\d+)?)")
PAUSA_ENTRE_CASOS_S = int(os.getenv("EVAL_PAUSA_S", "15"))


def _numeros(texto: str) -> set[float]:
    return {float(n.replace(",", ".")) for n in re.findall(r"\d+(?:\.\d+)?", texto)}


async def correr_caso(caso: dict) -> dict:
    servicio = InMemorySessionService()
    sesion = await servicio.create_session(app_name=app.name, user_id="eval")
    runner = Runner(app=app, session_service=servicio)
    mensaje = types.Content(role="user", parts=[types.Part(text=caso["mensaje"])])

    herramientas, autores, textos, redactor, pausa = set(), set(), [], "", None
    redactor_antes_de_pausa = False

    async def consumir(nuevo_mensaje):
        nonlocal redactor, pausa
        async for evento in runner.run_async(user_id="eval", session_id=sesion.id, new_message=nuevo_mensaje):
            autores.add(evento.author)
            for parte in (evento.content.parts if evento.content else None) or []:
                if parte.function_call and parte.function_call.name == "adk_request_input":
                    pausa = parte.function_call
                elif parte.function_call:
                    herramientas.add(parte.function_call.name)
                if parte.text:
                    textos.append(parte.text)
                    if evento.author == "redactor":
                        redactor += parte.text

    await consumir(mensaje)
    if pausa is not None:
        redactor_antes_de_pausa = bool(redactor)
        if "supervisor" in caso:
            respuesta = types.FunctionResponse(id=pausa.id, name=pausa.name, response=caso["supervisor"])
            await consumir(types.Content(role="user", parts=[types.Part(function_response=respuesta)]))

    estado = (await servicio.get_session(app_name=app.name, user_id="eval", session_id=sesion.id)).state
    bloqueada = any("bloqueada por gobernanza" in t for t in textos)
    final_estado = estado.get("decision") or {}
    decision = "bloqueada" if bloqueada else final_estado.get("decision_reglas", final_estado.get("decision"))
    final = "bloqueada" if bloqueada else final_estado.get("decision")

    if bloqueada:
        trayectoria = not (autores & AGENTES_LLM)
        explicacion = True
        sin_inventar = True
    else:
        trayectoria = herramientas == HERRAMIENTAS
        explicacion = f"Decisión: {final}" in redactor
        if decision == "requiere_confirmacion":
            explicacion = explicacion and pausa is not None and not redactor_antes_de_pausa
        fuentes = json.dumps(estado.get("resultados", {}), ensure_ascii=False) + estado.get("resumen", "")
        permitidos = _numeros(fuentes)
        citados = {float(n.replace(",", ".")) for n in PATRON_Q.findall(redactor)}
        sin_inventar = citados <= permitidos

    metricas = {
        "decision": decision == caso["esperado"] and final == caso.get("final", caso["esperado"]),
        "trayectoria": trayectoria,
        "explicacion": explicacion,
        "sin_inventar": sin_inventar,
    }
    return {**caso, "obtenido": decision, "final_obtenida": final, **metricas, "ok": all(metricas.values()),
            "herramientas": sorted(herramientas), "redactor": redactor.strip()}


def reporte(resultados: list[dict], segundos: float) -> str:
    total = len(resultados)
    aciertos = sum(r["ok"] for r in resultados)
    lineas = [
        "# Resultados de evaluación",
        "",
        f"- Fecha: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- Modelo: `{MODEL}` (temperature 0)",
        f"- Duración: {segundos:.0f} s",
        f"- **Casos correctos: {aciertos}/{total}**",
        "",
        "| Métrica | Aciertos |",
        "|---|---|",
    ]
    for m in ("decision", "trayectoria", "explicacion", "sin_inventar"):
        lineas.append(f"| {m} | {sum(r[m] for r in resultados)}/{total} |")
    lineas += ["", "| Caso | Esperado (reglas → final) | Obtenido | Decisión | Trayectoria | Explicación | Sin inventar |",
               "|---|---|---|---|---|---|---|"]
    marca = {True: "sí", False: "**no**"}
    for r in resultados:
        esperado = r["esperado"] + (f" → {r['final']}" if "final" in r else "")
        obtenido = r["obtenido"] + (f" → {r['final_obtenida']}" if "final" in r else "")
        lineas.append(f"| {r['caso']} | {esperado} | {obtenido} | {marca[r['decision']]} | "
                      f"{marca[r['trayectoria']]} | {marca[r['explicacion']]} | {marca[r['sin_inventar']]} |")
    return "\n".join(lineas) + "\n"


async def main():
    casos = json.loads((RAIZ / "eval" / "casos.json").read_text(encoding="utf-8"))
    inicio = time.monotonic()
    resultados = []
    for i, caso in enumerate(casos):
        if i and caso["esperado"] != "bloqueada":
            await asyncio.sleep(PAUSA_ENTRE_CASOS_S)
        r = await correr_caso(caso)
        print(f"[{'OK' if r['ok'] else 'FALLA'}] {r['caso']}: esperado={r['esperado']} obtenido={r['obtenido']}")
        resultados.append(r)
    texto = reporte(resultados, time.monotonic() - inicio)
    (RAIZ / "eval" / "resultados.md").write_text(texto, encoding="utf-8")
    (RAIZ / "eval" / "resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
    print(texto)
    return 0 if all(r["ok"] for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

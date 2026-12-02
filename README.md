# Revisor de viáticos multiagente · Multi-agent expense reviewer

> **Datos 100 % ficticios.** Personas, comunidades, montos y la ONG son inventados.
> **Fictitious data only.** People, communities, amounts and the NGO are made up.

**Los agentes proponen; las reglas y una persona deciden; todo queda auditado.**

Prototipo hecho con [Google ADK](https://adk.dev) 2.15 y Gemini que revisa solicitudes de viáticos del personal de campo de una ONG. Los agentes llaman herramientas y explican el resultado. La decisión la calcula código determinista, los casos de riesgo esperan a una persona, y cada paso queda registrado.

[English version below](#english)

![adk web: grafo de agentes y pausa para confirmación humana](docs/adk-web.png)

## Flujo

```mermaid
flowchart LR
    U([Mensaje]) --> G{{Guardrail<br/>DPI / tarjeta}}
    G -- bloqueado --> B([Respuesta con motivo])
    G --> C[recibir_solicitud<br/>código]
    C --> V[validador<br/>LLM + 3 herramientas]
    V --> R[riesgo<br/>LLM + 2 herramientas]
    R --> D{decidir<br/>código}
    D -- requiere confirmación --> H[/supervisor<br/>humano/]
    H --> W[redactor<br/>LLM sin herramientas]
    D -- aprobada / rechazada --> W
    G -.-> A[(audit.jsonl)]
    V -.-> A
    R -.-> A
    D -.-> A
    H -.-> A
```

| Paso | Tipo | Qué hace |
|---|---|---|
| `recibir_solicitud` | código | Toma un ID (`S-008`) o una solicitud en JSON y la guarda en el estado de sesión. |
| `validador` | LLM | Llama `validar_campos`, `validar_corte`, `validar_tope`. |
| `riesgo` | LLM | Llama `detectar_duplicado`, `marcar_monto_alto`. |
| `decidir` | código | Combina los resultados: rechazo > confirmación > aprobación. |
| `pedir_confirmacion` | humano | Pausa el flujo (`RequestInput`) hasta que el supervisor responde `aprobar` o `rechazar`. |
| `redactor` | LLM | Explica la decisión en español usando solo los datos oficiales. |

## Reglas de negocio

1. **Corte 16–15:** la fecha debe caer en el corte activo (16 de un mes al 15 del siguiente).
2. **Tope diario:** monto ≤ Q150. El kilometraje (Q1.75/km, ficticio) solo aplica a transporte propio.
3. **Campos obligatorios** y montos positivos.
4. **Duplicados:** mismo colaborador y fecha que una solicitud anterior → confirmación humana.
5. **Monto alto:** total > Q500 → confirmación humana.

Están en `revisor_viaticos/reglas.py`, son funciones puras y tienen tests.

## Gobernanza

- **Guardrail de entrada:** un plugin del `App` (`before_run_callback`) bloquea mensajes con DPI (13 dígitos) o números de tarjeta válidos (Luhn) antes de que corra cualquier agente. Responde con el motivo y nunca repite ni registra el valor.
- **Defensa en profundidad:** `before_model_callback` impide que un prompt con esos datos llegue al modelo.
- **Las cifras salen de las herramientas:** las herramientas reciben solo el ID y leen la solicitud del estado de sesión, así que el modelo no puede alterar montos ni fechas. La decisión se calcula en código; el redactor solo la explica.
- **Si un agente se salta una validación,** la decisión es `incompleta`, nunca una aprobación.
- **Confirmación humana:** nodo de grafo sin LLM. Cualquier respuesta que no sea un `aprobar` claro se rechaza.
- **Auditoría:** cada herramienta, decisión, bloqueo y confirmación humana se agrega a `audit/audit.jsonl` con `{timestamp, solicitud_id, agente, herramienta, resultado, decision, motivo}`. Hay un ejemplo en [`docs/audit-ejemplo.jsonl`](docs/audit-ejemplo.jsonl).

## Evaluación

| Qué | Resultado |
|---|---|
| Tests de reglas, guardrail y confirmación (`pytest`) | 52/52 |
| Evaluación de extremo a extremo contra Gemini | **8/8 casos** |

La evaluación (`eval/run_eval.py`) mide por caso: decisión exacta, trayectoria (se llamaron las 5 herramientas, o ningún agente si hubo bloqueo), que el redactor declare la decisión final, y que toda cifra en quetzales que menciona venga de las herramientas. Los casos de confirmación simulan la respuesta del supervisor. Reporte: [`eval/resultados.md`](eval/resultados.md).

## Cómo correrlo

Requisitos: Python 3.10+ y una clave de Gemini de [Google AI Studio](https://aistudio.google.com/app/apikey).

```bash
python -m venv .venv && source .venv/bin/activate   # o: uv venv
pip install -r requirements.txt
cp revisor_viaticos/.env.example revisor_viaticos/.env   # y pon tu GOOGLE_API_KEY

adk web --port 8000 .          # interfaz web: elige revisor_viaticos y escribe "S-008"
adk run revisor_viaticos       # terminal
pytest -q                      # tests (no usan el modelo)
python eval/run_eval.py        # evaluación contra el modelo (~2 min)
```

Prueba con `S-002` (aprobada), `S-005` (rechazada), `S-008` (pide confirmación) o un mensaje con un DPI ficticio como `2345 67890 1234` (bloqueado). `FECHA_REFERENCIA` (por defecto `2026-12-02`) fija el corte activo para que los resultados sean reproducibles.

## Decisiones

- **Grafo (`Workflow`) en vez de `SequentialAgent`:** la documentación de ADK 2 marca los workflows de plantilla como reemplazados por grafos. El grafo además permite nodos de código y nodos humanos entre los agentes.
- **Coordinador y decisión en código:** el orden de las validaciones y el resultado no dependen de un prompt. El LLM aporta lo que hace bien: orquestar herramientas y explicar.
- **Reglas deterministas con tests:** son verificables sin gastar cuota y sirven de referencia ("oráculo") para la evaluación.
- **Plugin en vez de callbacks por agente:** la gobernanza aplica a todo el `App`, incluido cualquier agente que se agregue después.
- **`temperature=0` y reintentos con backoff (429/503):** es un proceso de cumplimiento, no creativo, y el plan gratuito limita a 15 peticiones por minuto (una revisión hace ~5 llamadas).
- **Evaluación propia en vez de `adk eval`:** la señal clave es una etiqueta exacta más una trayectoria de herramientas. Migrarla a `adk eval` es el siguiente paso.

## Limitaciones y qué falta para producción

- Sesiones y auditoría locales (memoria y archivo JSONL). En producción: base de datos, log inmutable o firmado, y retención definida.
- Sin autenticación: no se verifica quién es el supervisor. Haría falta identidad (p. ej. Google Workspace) y roles.
- El guardrail solo detecta DPI y tarjetas con expresiones regulares. Se puede complementar con Sensitive Data Protection de Google Cloud.
- La evaluación es una sola corrida de 8 casos, y la métrica `sin_inventar` solo verifica que el número exista en los resultados de las herramientas.
- `adk web` es solo para desarrollo. El despliegue sería en Agent Engine o Cloud Run, con Vertex AI en lugar de una clave de AI Studio.

---

## English

**Agents propose; rules and a person decide; everything is audited.**

A prototype built with [Google ADK](https://adk.dev) 2.15 and Gemini that reviews field-staff expense requests for a fictitious NGO. Agents call tools and explain the outcome. The decision is computed by deterministic code, risky cases wait for a human, and every step is logged.

**Flow:** guardrail plugin → `recibir_solicitud` (code) → `validador` (LLM + 3 tools) → `riesgo` (LLM + 2 tools) → `decidir` (code) → human confirmation when needed (graph `RequestInput` node, no LLM) → `redactor` (LLM, no tools). See the diagram above.

**Rules:** 16th–15th pay period, Q150 daily cap, mileage only for own vehicle, required fields and positive amounts, duplicates (same person and date) and totals above Q500 require human confirmation. Pure Python with tests.

**Governance:**
- An `App`-level plugin blocks messages containing a Guatemalan ID number (DPI) or a Luhn-valid card number before any agent runs. `before_model_callback` adds defense in depth.
- Tools only receive the request ID and read the request from session state, so the model cannot alter amounts or dates.
- The decision is computed in code. If an agent skips a check, the result is `incompleta`, never an approval.
- Human confirmation fails closed: anything other than a clear `aprobar` is rejected.
- Every tool call, decision, block and human confirmation is appended to `audit/audit.jsonl`.

**Results:** 52/52 tests; **8/8** end-to-end evaluation cases against Gemini (decision, tool trajectory, explanation, no invented amounts). See [`eval/resultados.md`](eval/resultados.md).

**Run it:** see [Cómo correrlo](#cómo-correrlo). The commands are the same.

**Not production-ready yet:** sessions and the audit log are local, there is no authentication for the supervisor, the guardrail is regex-based, and the evaluation is a single 8-case run. Next steps: persistent storage, identity and roles, Cloud Sensitive Data Protection, migrating the evaluation to `adk eval`, and deploying to Agent Engine or Cloud Run with Vertex AI.

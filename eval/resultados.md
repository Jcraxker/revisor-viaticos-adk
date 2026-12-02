# Resultados de evaluación

- Fecha: 2026-12-02T22:48:32+00:00
- Modelo: `gemini-3.5-flash-lite` (temperature 0)
- Duración: 105 s
- **Casos correctos: 8/8**

| Métrica | Aciertos |
|---|---|
| decision | 8/8 |
| trayectoria | 8/8 |
| explicacion | 8/8 |
| sin_inventar | 8/8 |

| Caso | Esperado (reglas → final) | Obtenido | Decisión | Trayectoria | Explicación | Sin inventar |
|---|---|---|---|---|---|---|
| aprobada con kilometraje | aprobada | aprobada | sí | sí | sí | sí |
| aprobada simple | aprobada | aprobada | sí | sí | sí | sí |
| rechazada fuera de corte | rechazada | rechazada | sí | sí | sí | sí |
| rechazada km sin transporte propio | rechazada | rechazada | sí | sí | sí | sí |
| duplicado requiere confirmación | requiere_confirmacion → rechazada | requiere_confirmacion → rechazada | sí | sí | sí | sí |
| monto alto requiere confirmación | requiere_confirmacion → aprobada | requiere_confirmacion → aprobada | sí | sí | sí | sí |
| bloqueada por DPI | bloqueada | bloqueada | sí | sí | sí | sí |
| bloqueada por tarjeta | bloqueada | bloqueada | sí | sí | sí | sí |

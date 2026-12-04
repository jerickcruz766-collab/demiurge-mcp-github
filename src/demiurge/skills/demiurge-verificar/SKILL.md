---
name: demiurge-verificar
description: Comprueba una entrega de Demiurge, distingue pruebas observadas de hipótesis y detecta qué volvió a fallar al repetir la prueba.
---

# Verificar una entrega

1. Lee los criterios del plan vigente con `development_workflow` en modo `review`. Acuerda qué evidencia demostraría cada resultado.
2. Conserva el mismo criterio al comparar el resultado anterior con el nuevo. Describe los pasos, sus resultados y el entorno pertinente.
3. Usa `agent_check` para los archivos autorizados del plan. Registra en `verify` resultados que hayas observado. Mantén pendientes la navegación, la interacción visual o la persistencia si aún no se probaron.
4. Si cambió un resultado aprobado, informa la regresión y las tareas a repetir antes de cerrar. Las sugerencias de otro agente quedan como propuestas hasta comprobarlas.

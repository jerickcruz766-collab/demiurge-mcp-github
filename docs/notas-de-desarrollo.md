# Notas de desarrollo y evaluación de Demiurge

Revisión de documentación oficial y arquitectura: **4 de diciembre de 2026**. Esta revisión informa el diseño de Demiurge; no afirma que resultados publicados por terceros se reproduzcan aquí.

## Qué integra beta.20

Demiurge combina tres escalas locales de adaptación:

1. **Memoria asociativa rápida:** relaciona señales del proyecto con resultados observados, anticipa resultados con incertidumbre y propone una siguiente comprobación que cambia una señal a la vez.
2. **Consolidación más lenta:** replay intercalado y predictores con distintas tasas de actualización permiten conservar aprendizajes estables y corregirlos cuando una observación los contradice.
3. **Estrategias de proyecto:** compara guías en flujos distintos, registra hipótesis atómicas con método, prueba, falsador y padre, y solo las prueba en flujos posteriores a su formulación. Una regresión retira la estrategia activa.

Esto toma inspiración de Nested Learning/HOPE, que estudia procesos de optimización y memoria con ritmos distintos, y de ACE, que actualiza playbooks mediante unidades pequeñas y señales de ejecución. **No implementa sus arquitecturas de red ni modifica los pesos de un proveedor.** [Nested Learning, NeurIPS 2025](https://proceedings.neurips.cc/paper_files/paper/2025/hash/4309616aaed8e848009bc4a7ef73b493-Abstract-Conference.html) · [ACE, 2025](https://arxiv.org/abs/2510.04618)

La nueva herramienta MCP `learning_evidence` devuelve por proyecto y contexto las estrategias, los identificadores de los flujos que las probaron, la recompensa observada y si hubo regresión. Para evitar duplicar contenido que podría ser privado, no devuelve el texto de evidencia. Se puede abrir un flujo específico con `development_workflow` para revisar su evidencia original. La memoria y el aprendizaje no hacen solicitudes externas; una consulta al proveedor solo ocurre cuando el usuario selecciona una herramienta que realiza esa consulta.

## Qué enseñan las plataformas actuales y cómo lo aplicamos

| Plataforma | Documentación vigente pertinente | Aplicación en Demiurge |
| --- | --- | --- |
| OpenAI | Agents SDK documenta trazas de llamadas, herramientas, handoffs y guardrails; la guía de evals enfatiza conjuntos de prueba y graders. | Adoptamos trazabilidad local y tareas verificables; no añadimos exportación de trazas o evidencia a la nube ni dependemos del SDK de Agents para el servidor MCP. |
| Anthropic | Claude documenta tool use, prompt caching y edición/compactación del contexto. | Memoria persistente del proyecto se guarda localmente. El caché puede reducir trabajo repetido del modelo, pero no cuenta como aprendizaje permanente ni como prueba de verdad. |
| Google Gemini | La API entrega llamadas a función estructuradas para que la aplicación decida y ejecute la acción; también documenta context caching. | Demiurge conserva la ejecución de herramientas bajo control del cliente y mantiene la memoria fuera de la API. No asume que todos los modelos Gemini ofrecen el mismo conjunto de funciones. |
| NVIDIA | NIM ofrece endpoints estándar, pero herramientas y formatos pueden depender del modelo; NeMo Agent Toolkit publica prácticas de evaluación y perfilado por ejecución. | Usamos capacidades comprobadas por modelo y podemos adaptar la metodología de métricas. No incorporamos NeMo al runtime porque duplicaría componentes y aumentaría la instalación. |
| AMD | Ryzen AI Software 1.9 documenta endpoints `/api/v1` compatibles con OpenAI; la configuración vigente de Lemonade señala `localhost` y el puerto predeterminado `13305`. | Es una ruta prometedora para modelos locales sin clave de proveedor. No se anuncia como conectada en beta.20: aún hay que detectar el servidor, leer `/api/v1/models` y probar modelos/hardware reales. La futura alta debe probar primero el valor predeterminado y pedir una dirección alternativa solo si no responde. |

Fuentes oficiales: [OpenAI Agents SDK tracing](https://openai.github.io/openai-agents-python/tracing/) · [OpenAI evals](https://platform.openai.com/docs/guides/evals) · [Anthropic prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) · [Anthropic context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing) · [Gemini function calling](https://ai.google.dev/gemini-api/docs/function-calling) · [Gemini context caching](https://ai.google.dev/gemini-api/docs/caching) · [NVIDIA NIM](https://docs.api.nvidia.com/nim/docs/introduction) · [NVIDIA agent evaluation](https://docs.nvidia.com/nemo/agent-toolkit/latest/workflows/evaluate.html) · [AMD Ryzen AI server interface](https://ryzenai.docs.amd.com/en/latest/llm/server_interface.html) · [Lemonade API compatible con OpenAI](https://lemonade-server.ai/docs/api/openai/) · [Configuración y puerto predeterminado de Lemonade](https://lemonade-server.ai/docs/guide/configuration/).

## Límites que aún requieren prueba

- El sistema aprende políticas pequeñas de una tarea y contexto; **no aprende parámetros nuevos del modelo**, no reescribe código autónomamente y no garantiza que una correlación sea causal.
- Las pruebas automatizadas demuestran el comportamiento del motor local con datos controlados. Aún se necesitan resultados longitudinales con proyectos y usuarios externos.
- La selección de estrategia depende de resultados declarados en el flujo. Una futura evaluación debe separar pruebas automatizadas, revisión humana y datos declarados por el modelo o usuario.
- Las memorias se aíslan por proyecto en la base local; aún debe publicarse un benchmark de retención y contaminación entre proyectos con una métrica reproducible.
- No se anuncia soporte para modelos locales AMD Lemonade hasta probar instalación, detección en `localhost:13305`, descubrimiento de modelos, streaming y comportamiento sin hardware compatible.

## Validación para ganar confianza y visibilidad

La propuesta para terceros es **aprendizaje privado por proyecto con trazas auditables y regresión explícita**, no “inteligencia general” ni “automejora ilimitada”. Para sostenerla:

1. Repetir tareas emparejadas con modelo, prompt, presupuesto y proyecto idénticos; comparar aprendizaje habilitado contra deshabilitado.
2. Medir aprobación, errores, regresiones, tiempo, tokens y solicitudes auxiliares, con al menos tres repeticiones por tarea.
3. Ejecutar pruebas de retención, contradicción, borrado y aislamiento entre dos proyectos.
4. Probar con 5–8 principiantes y registrar tiempos, errores de configuración y comprensión de estados.
5. Publicar casos de prueba no sensibles, versión fijada, procedimiento y fallos; identificar claramente simulaciones.
6. Evaluar Lemonade en una máquina AMD compatible como una integración separada, sin exigirla a quienes ya usan proveedores API o Ollama.

La integración de `learning_evidence` cierra la brecha inmediata de explicabilidad: ahora se pueden inspeccionar los flujos que sustentan una política sin copiar datos privados a la respuesta. La validación externa y la integración local AMD son siguientes puertas de evidencia, no resultados que beta.20 ya haya conseguido. El [piloto de principiantes](piloto-principiantes-beta20.md) deja la tarea y la hoja de medición listas para ejecutar.

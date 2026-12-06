# Aprendizaje continuo en Demiurge

Desde la beta.14 Demiurge puede generar reglas de diagnóstico y contrastar hipótesis nuevas fuera del catálogo inicial. [Descubrimiento](descubrimiento.md)

En beta.20, `learning_evidence` muestra qué flujos locales sustentan cada estrategia, su recompensa y regresiones. La herramienta devuelve referencias a los flujos, no el texto original de la evidencia. Revisa el flujo con `development_workflow` antes de tratar una asociación como causa o hecho general.

## De dónde viene la idea

Behrouz, Razaviyayn, Zhong y Mirrokni presentaron **Nested Learning** en NeurIPS 2025. Su propuesta describe una red como varios problemas de optimización relacionados. Cada uno observa un flujo de información y se actualiza a su propio ritmo. Por ejemplo, la atención puede reaccionar a un nuevo token mientras otras partes de la red conservan información aprendida durante el entrenamiento. Los autores también interpretan la memoria de optimizadores como Adam como una forma de comprimir gradientes anteriores. [Artículo de NeurIPS](https://proceedings.neurips.cc/paper_files/paper/2025/hash/4309616aaed8e848009bc4a7ef73b493-Abstract-Conference.html) · [Artículo completo, secciones 3, 4 y 7](https://arxiv.org/html/2512.24695v1)

**HOPE** es la arquitectura experimental del trabajo. Combina una variante de Titans que puede adaptar su memoria y su regla de actualización con un sistema de memoria continua, CMS, compuesto por bloques con distintas frecuencias de actualización. En la tabla 2 del artículo completo, la variante de 1,3 mil millones de parámetros entrenada con 100 mil millones de tokens obtuvo un promedio de 58,04 en las tareas de razonamiento reportadas, frente a 56,82 para Titans en esa comparación. También se ensayaron clasificación incremental, comprensión de contexto largo y retención de hechos. Son resultados de modelos y conjuntos de prueba concretos. [HOPE y sus experimentos, secciones 8 y 9](https://arxiv.org/html/2512.24695v1#S9)

En recuperación de información en contextos cortos, los Transformers lideraron la comparación de la tabla 3. La prueba que llega a 10 millones de tokens mide una tarea específica de recuperación y razonamiento, con adaptación previa a esa tarea. El diseño busca reducir el olvido catastrófico, que ocurre cuando el aprendizaje nuevo perjudica capacidades anteriores. Las tablas muestran el alcance de la evidencia para los experimentos publicados. [Contexto largo y recuperación, secciones 9.2 y 9.4](https://arxiv.org/html/2512.24695v1#S9)

En 2026, **Language Models Need Sleep** estudió un ciclo de consolidación de memoria mediante destilación y de práctica con ejemplos sintéticos mediante aprendizaje por refuerzo. Sirve de referencia para separar lo que el sistema acaba de observar de lo que conserva tras una evaluación. Entrenar una arquitectura de esa familia seguiría siendo un proyecto de investigación con acceso a los pesos del modelo y presupuesto de cómputo. [Artículo revisado](https://arxiv.org/abs/2606.03979) · [Google Research](https://research.google/blog/the-sleep-framework-a-new-way-for-llms-to-retain-knowledge-in-continual-learning/)

Al trabajar con un asistente cuyos pesos administra un proveedor, la parte que Demiurge puede entrenar es el modelo que elige cómo asistir. **Agent Workflow Memory** aporta evidencia sobre reutilización de rutinas y **Reflexion** sobre feedback incorporado a la memoria del agente. **JitRL** adapta la distribución de acciones con acceso a los logits y **GEPA** optimiza instrucciones con un evaluador. Una revisión crítica encontró que la corrección suele ser más fiable con señales externas, lo que motiva exigir resultados observados. [Agent Workflow Memory](https://proceedings.mlr.press/v267/wang25bx.html) · [Reflexion](https://arxiv.org/abs/2303.11366) · [JitRL](https://proceedings.mlr.press/v306/li26cv.html) · [GEPA](https://arxiv.org/abs/2507.19457) · [Revisión de autocorrección](https://doi.org/10.1162/tacl_a_00713)

## Qué aprende la beta.13

El servidor MCP mantiene un aprendiz numérico local que ordena estrategias para tareas comparables. Usa una clave por proyecto, contexto y estrategia. El asistente ejecuta las tareas y sus pruebas con las herramientas que ya tiene. Demiurge incorpora el resultado de dos estrategias probadas desde el mismo punto de partida. Una estrategia gana si pasa una comprobación que la guía base falló, o si ambas pasan y la estrategia necesita menos intentos. Los empates se conservan como evidencia neutra.

| Nivel | Qué cambia | Cuándo |
| --- | --- | --- |
| Reciente | Dos estimadores actualizan el valor esperado de una estrategia con distinta sensibilidad. | Cada comparación observada. |
| Calibración | Elige la sensibilidad que haya predicho mejor los resultados recientes. Compara predicciones hechas antes de ver el resultado de cada caso. | Cada dos comparaciones. |
| Consolidación | Los dos primeros flujos permiten proponer la estrategia. Una mejora en un tercer flujo independiente permite incorporarla a la guía. El valor consolidado da más peso a resultados persistentes. | Cada grupo de tres flujos distintos. |
| Recuperación | Retira una estrategia si falla una comprobación que la guía base supera o si pierde dos comparaciones seguidas. Puede utilizar otra estrategia ya consolidada. Una retirada puede revertirse con evidencia nueva. | En cuanto se observa la regresión. |

Los dos estimadores usan la actualización `predicción += sensibilidad × (resultado − predicción)`. La calibración aprende qué actualización usar midiendo el error cuadrático futuro de cada estimador. Los valores y la estrategia recomendada se reconstruyen desde las observaciones guardadas en SQLite, también al abrir otro chat o reiniciar. Demiurge conserva una única observación por flujo, contexto y estrategia. Corregir ese resultado reemplaza y reevalúa la observación. La guía base y todas sus pruebas siguen disponibles siempre.

En esta beta el aprendiz elige entre una comprobación aislada, una lista de comprobación y la combinación de ambas. Puede cambiar de estrategia y ajustar cuánto pesa la evidencia reciente. El modelo que toma esa decisión es de Demiurge. Los pesos de Claude, ChatGPT, NVIDIA y AMD los administra cada proveedor. En ECC ya existen ideas de lecciones pequeñas y alcance por proyecto. La implementación y el evaluador de Demiurge tienen código propio y usan el flujo de verificación que ya existía. [Aprendizaje por proyecto en ECC](https://github.com/affaan-m/ECC/blob/main/skills/continuous-learning-v2/SKILL.md) · [Avisos del proyecto](../THIRD_PARTY_NOTICES.md)

## Usarlo desde el chat

Un ejemplo para Claude Desktop o Codex con Demiurge instalado:

> Usa Demiurge para aprender qué método funciona en el proyecto `mi-web`. Comprueba el formulario de contacto. Si tienes dos copias equivalentes, prueba la guía normal y después la lista de comprobación. Registra los resultados que observes y continúa con el resto del plan.

`development_workflow` activa el aprendizaje cuando la especificación incluye `learning_project`. Cada flujo usa un nombre distinto y las tareas comparables pueden compartir un `learning_context`. Por ejemplo, `envio-formulario` y `datos-al-recargar` merecen contextos diferentes. Si omites el contexto, Demiurge lo deduce del objetivo y los requisitos. La operación `verify` registra el resultado normal, con una comparación opcional cuando se comprobaron ambos recorridos.

```json
{
  "task": 1,
  "outcome": "passed",
  "evidence": "El formulario confirmó el envío y el registro siguió visible al recargar.",
  "comparison": {
    "strategy": "checklist",
    "attempts": 1,
    "baseline_outcome": "passed",
    "baseline_attempts": 3
  }
}
```

Puedes decir «Muéstrame qué aprendió Demiurge sobre `mi-web`» o pedir «Pausa el aprendizaje en `mi-web`». `learning_memory` muestra las comparaciones por estrategia, el valor reciente, la sensibilidad elegida y los retrocesos. Pausar vuelve a la guía base y deja de incorporar comparaciones al aprendiz. Las verificaciones que registres siguen en el historial del flujo. Reanudar recupera las observaciones anteriores. El aprendiz funciona sin claves, incluso con el equipo desconectado, y la vista previa web de ChatGPT conserva la guía pública.

## Comprobar una mejora

Desde la raíz, con el paquete de desarrollo instalado:

```powershell
.\.venv\Scripts\python.exe -X utf8 examples/nested_learning_replay.py
```

El ejemplo abre dos procesos MCP consecutivos sobre datos temporales. El primero aprende de tres formularios HTML de prueba. El segundo recomienda una estrategia para tres formularios nuevos y la compara con una base que corrige un problema por ciclo. Se cuentan ciclos de comprobación del ejemplo. Las pruebas unitarias también comprueban rechazo de una estrategia que empata en su tercer caso, retirada al observar una regresión, recuperación con nueva evidencia, cambio a una estrategia alternativa, pausa y aislamiento entre proyectos y contextos.

Para medir resultados con personas, usa tareas y versiones que no hayan alimentado el aprendizaje. Compara guía sin memoria y guía con memoria, con el mismo cliente, permisos y modelo. Registra éxito de cada comprobación, intentos fallidos, tiempo hasta verificar y llamadas externas. Los ejemplos HTML permiten verificar el algoritmo y la persistencia. El ahorro de tiempo o turnos en tareas reales requiere ese piloto. [Protocolo de evaluación del proyecto](evaluacion.md)

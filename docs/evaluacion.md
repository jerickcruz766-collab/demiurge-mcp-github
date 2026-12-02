# Cómo evaluar el ahorro de tokens

La hipótesis es que un agente puede gastar menos manteniendo la calidad cuando reaprovecha lo aprendido del repositorio, reduce herramientas poco pertinentes y cambia de enfoque al estancarse. Las consultas a proveedores adicionales también cuentan.

## Prueba de Claude Free

Usa la misma cuenta gratuita, las mismas tareas y el mismo punto de partida. Abre un chat nuevo para cada ejecución. Compara el flujo habitual con el flujo que invoca `development_guide` o `task_checkpoint`. Las herramientas locales funcionan con una sola extensión y sin consultas auxiliares.

| Tarea | Evidencia que debe pasar antes de comparar uso |
| --- | --- |
| Web personal con datos | Crear un registro, reiniciar y verlo en la interfaz. |
| Diseño de una pantalla | Completar la acción principal en escritorio, móvil y con teclado. |
| Fallo que se repite | Encontrar un caso reproducible, variar una hipótesis y volver a pasar la prueba original. |
| Retomar en otro chat | Recuperar el objetivo, las decisiones verificadas y el siguiente paso por nombre. |

Registra tareas resueltas, turnos, intentos fallidos y tiempo hasta la verificación. Si el cliente no muestra tokens, usa las métricas observadas y deja ese dato como no disponible. Cuenta aparte cualquier consulta externa que se pida para contrastar una hipótesis.

## Carga el plugin de referencia

El [plugin oficial de TokenEconomizer](https://github.com/microsoft/TokenEconomizer/blob/1bfeccdcecf48333b22762ad1dd9e36c6dc065df/plugin/README.md#claude-code) se instala desde una copia separada.

```text
git clone https://github.com/microsoft/TokenEconomizer.git
git -C TokenEconomizer checkout --detach 1bfeccdcecf48333b22762ad1dd9e36c6dc065df
claude --plugin-dir /ruta/absoluta/TokenEconomizer/plugin
```

Claude Code debe estar instalado y habilitado en tu cuenta. Usa `/tokeneconomizer:status` para comprobar que el plugin cargó. Para aislar el efecto de los micro-skills en el primer piloto, configura `microskills=envfacts`, `toolprune=propose` y `loopguard=off`. Revisa el estado efectivo y desactiva cualquier función con llamadas que no puedas medir. [Ajustes de TokenEconomizer](https://github.com/microsoft/TokenEconomizer/tree/1bfeccdcecf48333b22762ad1dd9e36c6dc065df#settings)

En Codex, añade la copia fijada mediante `codex plugin marketplace add RUTA_TOKENECONOMIZER` y `codex plugin add tokeneconomizer@tokeneconomizer`. Abre un repositorio de piloto y revisa los hooks que el cliente pide autorizar. Confirma el estado con `$tokeneconomizer:status`. La serie base usa una configuración sin el plugin. [Instrucciones del mantenedor](https://github.com/microsoft/TokenEconomizer/tree/1bfeccdcecf48333b22762ad1dd9e36c6dc065df#quick-start)

## Compara sesiones emparejadas

1. Elige tareas verificables. Fija el modelo exacto, la versión de Claude Code, el commit de cada tarea, los permisos y el comando que comprobará el resultado. Prepara dos copias con el mismo punto de partida.
2. Ejecuta la serie base sin el plugin. En la optimizada, carga la revisión fijada. Conserva el aprendizaje dentro de la serie optimizada usando un `TOKENECONOMIZER_HOME` dedicado. Iguala el orden de tareas y las condiciones de caché. Para un informe público repite en varias series.
3. En Claude Code captura `claude -p --output-format json` y añade `--plugin-dir` en la serie optimizada. En Codex captura una ejecución por tarea de `codex exec --json --model ID_MODELO "PROMPT"` en un archivo `.jsonl`. Si hay llamadas auxiliares guárdalas por separado e inclúyelas en el manifiesto.
4. Ejecuta la verificación independiente y registra todos los resultados, incluidos los fallos. Si falta telemetría de una ejecución, decláralo al publicar.

Las rutas del manifiesto son relativas a su carpeta. Cada par corresponde a la misma tarea y repetición. Usa una lista auxiliar vacía solo si no hubo llamadas adicionales.

```json
{
  "version": 1,
  "agent": "claude-code",
  "model": "ID exacto del modelo utilizado",
  "pairs": [
    {
      "id": "tarea-01-repeticion-01",
      "baseline": {"result": "base-01.json", "tests_passed": true, "auxiliary": []},
      "optimized": {"result": "optimizado-01.json", "tests_passed": true, "auxiliary": []}
    }
  ]
}
```

```text
demiurge compare eval-runs/comparacion.json
```

El informe enumera tareas resueltas, regresiones, tokens de entrada, salida y caché, y coste estimado por tarea resuelta. La demostración usa datos simulados. El coste que devuelve Claude Code es una estimación del cliente. [Referencia CLI](https://code.claude.com/docs/en/cli-reference), [Uso de ResultMessage](https://platform.claude.com/cookbook/claude-agent-sdk-04-migrating-from-openai-agents-sdk)

Para Codex usa `agent: "codex"` y archivos `.jsonl`. Demiurge resta la entrada en caché de la entrada total y cuenta la salida una sola vez. La escritura de caché y el coste en USD no se desglosan en estos eventos. Haz una comparación independiente para cada agente. [Eventos JSONL de Codex](https://developers.openai.com/codex/noninteractive)

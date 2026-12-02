# Descubrimiento en Demiurge

Demiurge puede formular una explicación comprobable con el modelo que ya usas en el chat. También puede crear por sí mismo un método de diagnóstico a partir de mediciones locales. Ambos caminos conservan las propuestas y sus resultados por proyecto y por tipo de tarea.

## Explorar una hipótesis abierta

Desde Claude Desktop o Codex, puedes pedir «Usa Demiurge en el proyecto `mi-web`. Propón una hipótesis sobre por qué el formulario deja de actualizarse. Diseña una prueba que pueda refutarla y contrástala en una copia de trabajo».

El asistente puede registrar una idea propia con `research_method`. Incluye qué predice, cómo probarla y qué resultado la refutaría. Cada idea recibe un identificador que sirve para registrar comparaciones en `development_workflow`. El campo `parent` enlaza una variante con la idea que la originó. Cambiar el nombre de un método idéntico conserva su identificador. Si una prueba contradice una hipótesis, el resultado permite que la siguiente iteración cambie el método o investigue otra causa.

Los flujos usados para comprobar una idea deben planificarse después de registrarla. La memoria existente compara ambas estrategias desde el mismo punto de partida, cuenta flujos distintos y conserva los requisitos originales. El asistente ejecuta las pruebas y registra evidencia observada. Con una mejora en tres flujos distintos, la guía puede recomendar ese método en un flujo posterior. Una regresión frente a la guía base lo retira. Las ideas almacenadas se muestran como propuestas de trabajo y no ejecutan acciones por su cuenta. [Evaluación del aprendizaje](aprendizaje-continuo.md#qué-aprende-la-beta13)

## Descubrimiento local sin claves

`discover_checks` busca el orden que permite encontrar antes un fallo. Recibe resultados medidos de comprobaciones independientes sobre una misma copia. Cada observación usa un identificador nuevo, el resultado integral esperado y las señales que se conocían **antes** de diagnosticar el fallo. El orden recibido en el primer caso es el punto de comparación. Usa la misma unidad en todos los casos, por ejemplo comprobaciones elementales o milisegundos medidos bajo las mismas condiciones.

1. A partir de seis casos, Demiurge calcula el orden que minimiza el coste de encontrar el primer fallo. También prueba reglas condicionales a partir de las señales observadas, como empezar por teclado en un contexto y por recarga en otro. Cada orden conserva todas las comprobaciones. Para aprobar, todas deben pasar.
2. La propuesta se congela y se contrasta con los tres casos que llegan después. Se incorpora si cuesta menos que la guía base y que el método vigente, y no pierde frente al vigente en la mayoría de esos casos. Ante dos casos consecutivos peores que la base, el método se retira.
3. La búsqueda continúa con las observaciones recientes. Una regla nueva puede sustituir a una anterior sin esperar una versión de Demiurge. El historial conserva propuestas descartadas, resultados y, cuando procede, la versión de la que partió un método.

Para descartar una hipótesis causal hace falta una prueba que cambie la causa propuesta manteniendo las demás condiciones. La regla automática identifica qué señal ayuda a ordenar comprobaciones en los casos observados. Puedes revisar la política y las comparaciones en el chat, y `learning_memory` permite pausar el proyecto. El motor local registra medidas y devuelve un orden. El asistente conserva el control de los cambios y de la ejecución de pruebas.

Un caso para `discover_checks` se registra con estos datos:

```json
{
  "project": "mi-web",
  "context": "envio-formulario",
  "observed": {
    "name": "contacto-01",
    "signals": ["solo-teclado"],
    "checks": [
      {"name": "visual", "passed": true, "cost": 4},
      {"name": "teclado", "passed": false, "cost": 2},
      {"name": "recarga", "passed": true, "cost": 5}
    ],
    "expected_passed": false
  }
}
```

Usa `signals` sin `observed` para consultar el orden aplicable a un caso antes de ejecutarlo. La misma memoria puede proponer su política en `development_workflow` si la tarea usa ese proyecto y contexto.

## Ensayo reproducible

Con el paquete de desarrollo instalado, el ejemplo mide comprobaciones sobre capturas HTML construidas para la prueba. Reinicia el servidor, conserva la primera regla y cambia los casos para comprobar que la regla se retira y se genera otra.

```powershell
.\.venv\Scripts\python.exe -X utf8 examples/discovery_replay.py
```

El ensayo compara el coste de diagnóstico sobre entradas controladas. La formulación de hipótesis conversacional y la transferencia a tareas reales deben medirse en el cliente y el proyecto donde se vayan a usar. [Protocolo de evaluación](evaluacion.md)

## Referencias

AlphaEvolve y ShinkaEvolve estudian la búsqueda de soluciones nuevas combinando propuestas, evaluadores y un historial de candidatos. Nested Learning y Language Models Need Sleep estudian la actualización a varios ritmos y la consolidación de aprendizajes. Aquí esos principios orientan un buscador local de reglas y un registro de hipótesis comprobables y revisables. [AlphaEvolve](https://arxiv.org/abs/2506.13131) · [ShinkaEvolve](https://sakana.ai/shinka-evolve/) · [Nested Learning](https://arxiv.org/abs/2512.24695) · [Language Models Need Sleep](https://arxiv.org/abs/2606.03979)

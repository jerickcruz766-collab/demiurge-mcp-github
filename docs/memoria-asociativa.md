# Memoria asociativa de Demiurge

Demiurge aprende qué señales anticipan un resultado en un proyecto. Puede recordar experiencias parecidas, reconocer combinaciones, corregir una predicción y proponer una prueba. El aprendizaje se activa al recibir evidencia y se conserva en el equipo entre conversaciones. Las reglas de diagnóstico y las hipótesis de la beta.14 aprovechan el mismo flujo de observaciones. [Descubrimiento en Demiurge](descubrimiento.md)

## Qué tomamos de la investigación del cerebro

| Hallazgo o modelo | Aplicación en Demiurge |
| --- | --- |
| La fuerza de las sinapsis puede cambiar con la actividad de las neuronas. Bi y Poo estudiaron aumentos y disminuciones de fuerza dependientes del orden temporal de los impulsos en cultivos de neuronas hipocampales. [Experimento](https://pmc.ncbi.nlm.nih.gov/articles/PMC6793365/) | Una conexión digital entre una señal y un resultado gana o pierde fuerza con la evidencia. También se forman conexiones para pares de señales. |
| El modelo de sistemas complementarios de aprendizaje explica cómo aprender episodios rápidamente y extraer regularidades más despacio. [McClelland, McNaughton y O’Reilly](https://stanford.edu/~jlmcc/papers/McCMcNaughtonOReilly95.pdf) | Se guardan episodios y dos estimaciones distintas. La rápida cambia con cada experiencia y la consolidada aprende en bloques. |
| Se observó reactivación de patrones hipocampales durante el sueño de roedores y reactivación selectiva de neuronas al recordar episodios en personas. [Wilson y McNaughton](https://web.stanford.edu/~jlmcc/Presentations/MW94.pdf) · [Gelbard-Sagiv y colaboradores](https://pmc.ncbi.nlm.nih.gov/articles/PMC2650423/) | Una señal parcial puede recuperar episodios con señales parecidas. En la consolidación se intercalan episodios anteriores de conjuntos de señales diferentes. |
| Experimentos de aprendizaje por recompensa observaron respuestas neuronales relacionadas con la diferencia entre recompensa esperada y obtenida. [Schultz, Dayan y Montague](https://doi.org/10.1126/science.275.5306.1593) | Se registra el pronóstico antes de aprender del resultado. Su error ayuda a elegir cuándo confiar en la memoria rápida o en la consolidada. |

Estos son principios de diseño. El sistema implementado es una memoria numérica local para señales y resultados que pueden medirse. Emplea las ideas de Nested Learning de actualización a distintos ritmos y consolidación. [Nested Learning](https://arxiv.org/abs/2512.24695)

## Cómo aprende y se corrige

1. **Observa.** Un episodio contiene señales disponibles antes de la prueba, como `formato-xml` y `lector-json`, y hechos medidos, como `lectura-correcta`. El sistema guarda el pronóstico previo y el resultado que ocurrió.
2. **Cambia conexiones.** Actualiza tanto las señales individuales como las combinaciones de dos. Al consultar un caso, favorece las conexiones informativas con respaldo observado. Si solo conoce un resultado general, usa la estimación del contexto.
3. **Consolida.** Cada cuatro episodios, actualiza la memoria estable con los casos nuevos e intercala ejemplos viejos de otras combinaciones. Los recuerdos reactivados influyen en la estimación sin añadir casos nuevos al recuento.
4. **Revisa.** Compara el error de ambos ritmos antes de aprender de cada episodio. Una discrepancia sostenida puede dar prioridad a la memoria rápida. El cambio se incorpora gradualmente al consolidar.
5. **Propone qué comprobar.** Cuando hay incertidumbre o desacuerdo, sugiere cambiar una señal y mantener las demás. Puede recuperar una analogía de otro contexto del mismo proyecto y proponer que se compruebe aquí. Cada contexto conserva su propia evidencia.

## Usarlo desde un chat

> Usa la memoria de Demiurge para el proyecto `mi-web`. Relaciona las señales previas con lo que ocurra al recargar el formulario. Registra solo resultados que realmente compruebes. Cuando veas dos explicaciones posibles, sugiere una prueba que permita distinguirlas.

Los resultados verificados con `development_workflow` se incorporan automáticamente cuando la especificación incluye `learning_project`. Las tareas pueden declarar `memory_cues` en el plan. Una verificación que cambia de resultado registra un nuevo episodio. `discover_checks` también registra sus casos medidos. `brain_memory` permite consultar señales o registrar un experimento de otro tipo. El siguiente ejemplo describe una observación ya realizada.

```json
{
  "project": "mi-web",
  "context": "compatibilidad",
  "observed": {
    "name": "lector-b12-caso-07",
    "cues": ["formato-xml", "lector-json"],
    "results": [{"name": "lectura-correcta", "present": false}]
  }
}
```

Consulta `brain_memory` con `cues` y sin `observed` para obtener un pronóstico **antes** de la prueba. Las estimaciones están entre 0 y 1. Son puntuaciones predictivas del modelo local, con el número de experiencias usadas. Usar una señal para predecir permite orientar una comprobación. Atribuirle causalidad requiere una intervención comparada. `learning_memory` permite pausar la incorporación de episodios en todo el proyecto. Los datos son etiquetas y resultados que llegan mediante esas herramientas. El motor de memoria funciona sin claves ni llamadas externas.

## Verificación reproducible

El ejemplo procesa entradas sintéticas con lectores JSON y XML de Python. Tras veinte episodios, reinicia el servidor y compara el error en cuatro entradas nuevas contra un estimador que desconoce las señales. Después actualiza el lector en el ensayo, registra el cambio observado y comprueba que Demiurge corrige una expectativa mientras conserva otra asociación.

```powershell
.\.venv\Scripts\python.exe -X utf8 examples/cognitive_replay.py
```

El error medido es el promedio del cuadrado de la diferencia entre el pronóstico y el resultado. Menor es mejor. Ese ensayo demuestra el comportamiento del mecanismo local. El uso con proyectos reales, datos variados y conversación dentro de Claude Desktop Free requiere evaluación por separado. [Método de evaluación](evaluacion.md)

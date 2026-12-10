# Verificación de la beta

## Panel local bajo demanda

- Se ejecutaron **315 pruebas** en Windows con el paquete instalado; 16 quedaron omitidas por extras opcionales. Las nuevas cubren `GET /health` público sin clave ni token, el sondeo pasivo que no reinicia la inactividad, el apagado del servidor embebido por inactividad con reapertura en el mismo puerto, el arranque único del panel con reutilización de puerto, token e instancia, la caída a un puerto libre cuando el guardado está ocupado y el error de puerto fijo explícito sin imprimir la clave.
- `demiurge panel-serve --idle-timeout 0.5 --port 0` arrancó, respondió y se detuvo solo: **1,76 s** contando el arranque del intérprete. El estado efímero desapareció al cerrar y el candado quedó libre; el segundo `ensure` reutilizó el mismo puerto, token e instancia con `reused=True`.
- El panel real abrió en `/` con **8 fichas** y en `/panel` con el orbe y el registro de actividad: **100/100** en accesibilidad, buenas prácticas y SEO, **0 errores de consola** y **0 desbordes**. Tras detener el proceso del panel, el botón **Actualizar** mostró el aviso de inactividad y la dirección para volver a abrirlo.
- El formulario del MCP y el panel de práctica comparten ahora un único proceso local y una sola dirección guardada. `open-ui` y `start` despiertan el panel y terminan; `remote`/`serve` siguen siendo explícitos y no se apagan por inactividad.
- Flujo **Verify** en Windows, macOS y Linux con Python 3.10 y 3.13: seis trabajos en verde, sin cancelaciones en cascada.
- La única dependencia nueva es `tomli` en Python 3.10 para leer `pyproject.toml`; no se añadieron fuentes externas ni imágenes. Las pruebas de subproceso usan una carpeta temporal del repositorio.

## Evidencia por versión y reanudación en 0.1.0-beta.19

- Pasaron **96 pruebas**. En «Faro de Papel», los enlaces internos pasaron de **1/2 a 2/2** y los controles editoriales mantuvieron **4/4**. La misma versión reutilizó ambos resultados. Cambiar los bytes obligó a renovar la revisión humana. Cambiar el objetivo a un borrador reutilizó los controles válidos y retiró el paso anterior del plan.
- Se interrumpió un proceso real de `agent-check --watch`. Después de tres guardados del mismo HTML, `--resume-watch` realizó una sola reanudación, verificó los dos controles y conservó el plazo. El recorrido registró **cero consultas a proveedores**.
- En Edge sin conexión, Portátil recuperó una cápsula de plan. Al cambiar el objetivo, dejó fuera la acción anterior y presentó la evidencia como histórica. Hubo **cero solicitudes HTTP/HTTPS y cero errores del script**. El MCPB pasó el validador, se reprodujo byte por byte y arrancó con UV. Un segundo proceso recuperó el plan y la cápsula que se guardaron en el primero.

El caso de prueba es HTML ficticio y las comprobaciones son estáticas. Las revisiones humanas se registran por versión en el flujo local. [Uso](agente-local.md)

## Clientes y cápsulas en 0.1.0-beta.18

- Pasaron **94 pruebas** en Windows. Se comprobó la instalación por carpeta en OpenCode V1 y V2 y Claude Code, la conservación de modelos y entradas existentes, las tres skills, la importación que conserva verificaciones pendientes y la reanudación de comprobaciones tras un cambio.
- **OpenCode 1.19.5** conectó el servidor en `mcp list`. **OpenCode 2.4.3** confirmó `connected` mediante la API local del cliente, delimitada a la carpeta de prueba. Las conexiones usaron perfiles aislados y no invocaron un modelo. El listado inicial de la CLI V2 puede aparecer vacío.
- Edge abrió el HTML autónomo con red desconectada. Pasaron la selección de receta, copia manual, rechazo de JSON inválido, revisión de texto no interpretado y descarga. Hubo **0 solicitudes HTTP/HTTPS y 0 errores de JavaScript**. Demiurge leyó también una cápsula creada por la implementación de FreeTier Pilot.
- El MCPB pasó validación oficial, se reprodujo byte por byte y arrancó mediante UV. El servidor expuso **18 herramientas**, devolvió una guía MCP y recuperó la cápsula guardada desde otro proceso. La prueba usó archivos reales de Demiurge y mantuvo una revisión humana pendiente.

Quedan por probar el flujo conversacional con cuentas reales de Claude Desktop, Claude Code y ChatGPT/Codex. [Ruta por plan](planes-y-clientes.md)

## Agente local en 0.1.0-beta.17

- Pasaron **89 pruebas** en Windows. Las nuevas pruebas comprobaron ejecución paralela, reanudación por terminal, detección de una regresión, aislamiento de rutas, límites de lectura e instalación opcional de los perfiles de Codex. Los perfiles preexistentes se conservan.
- El manifiesto pasó el validador oficial y dos compilaciones del paquete coincidieron byte por byte. Se arrancó el paquete con UV en un entorno temporal y se usaron archivos del proyecto Demiurge. El agente verificó **2 tareas de archivos**, dejó **1 revisión manual pendiente** y realizó **0 consultas a proveedores**. Un segundo proceso MCP recuperó la misma revisión del plan.
- Los perfiles `demiurge_plan_review` y `demiurge_evidence_review` se verificaron en el instalador. Queda invocarlos con el modelo desde una sesión real de Codex y probar el recorrido conversacional de `agent_check` en Claude Desktop Free. [Uso y fuentes](agente-local.md)

## Memoria por carpeta en 0.1.0-beta.16

- Pasaron **85 pruebas**. Se verificó que la instalación por carpeta vincula flujos y memoria sin pedir un nombre de proyecto. Dos carpetas con el mismo nombre mantuvieron flujos distintos. El adaptador descartó eventos ambiguos, pendientes, remotos, repetidos y de otra carpeta. La prueba bloqueó la lectura de archivos y la enumeración de directorios durante la captura.
- El ejemplo ejecutó pruebas reales de `unittest` en dos proyectos de prueba y entregó sus salidas al adaptador con eventos controlados. Se recuperaron un resultado aprobado y un fallo por MCP desde memorias separadas. La reposición de la misma llamada dejó un solo episodio por proyecto. La instalación repetida conservó las entradas preexistentes. También se ejecutó el comando generado para los hooks a través de PowerShell con una ruta que contiene espacios.
- Dos compilaciones del MCPB dieron el mismo SHA-256. El manifiesto pasó el validador. La entrada del paquete reprodujo los dos proyectos con UV y arrancó también con el selector vacío, en modo general. La ruta fija contiene beta.16 y se conservó beta.15.

La aparición del selector en la interfaz de Claude Desktop y la ejecución de los hooks por el cliente Codex en una sesión real quedan pendientes de verificar. [Instalación y alcance por cliente](memoria-por-proyecto.md)

## Memoria asociativa en 0.1.0-beta.15

- Pasaron **82 pruebas**. Las cuatro nuevas prueban la formación de combinaciones, el registro del pronóstico previo, la recuperación tras reiniciar, la corrección ante contradicciones, el aislamiento entre proyectos y la incorporación automática de resultados de tareas y diagnósticos. Las analogías se ofrecen como comprobaciones pendientes en su contexto nuevo.
- El ensayo con lectores reales de Python usó entradas sintéticas. Tras veinte episodios y un reinicio, el error cuadrático medio en cuatro entradas nuevas fue **0,001** con señales frente a **0,256** con la referencia sin señales. Después de actualizar el lector del ensayo, la estimación para el caso que cambió pasó de **0,025 a 0,967**. La asociación de referencia se mantuvo por encima de **0,96**. En la última consolidación se reactivaron tres episodios anteriores. El ensayo realizó cero consultas externas.
- Dos compilaciones del MCPB produjeron el mismo SHA-256. El manifiesto pasó el validador y la entrada del paquete reprodujo el ensayo con UV en un entorno aislado. Se conservó la beta.14 y la ruta fija contiene beta.15.

Queda evaluar la memoria con tareas de usuarios y dentro de una conversación real de Claude Desktop Free. [Diseño, fuentes y ejemplo](memoria-asociativa.md)

## Descubrimiento y renovación en 0.1.0-beta.14

- Pasaron **78 pruebas**. Las nuevas pruebas cubren generación de una regla, evidencia posterior, rechazo por falta de mejora, retirada ante un cambio del patrón, generación de un reemplazo, continuidad entre procesos y aislamiento del contexto. También comprueban el registro y uso de una hipótesis abierta, su derivación y el rechazo de flujos planificados antes de formularla.
- El ensayo sobre capturas HTML de prueba midió comprobaciones elementales para encontrar el primer fallo. En tres casos posteriores, la primera regla redujo el coste de **23 a 9**. Cuando aparecieron fallos visuales con una señal nueva, la regla anterior se retiró. Una segunda regla redujo el coste de **21 a 13** en tres casos posteriores adicionales. El ensayo conservó las comprobaciones necesarias y registró cero consultas a proveedores.
- El manifiesto MCPB pasó el validador y dos compilaciones produjeron el mismo SHA-256. La entrada del paquete arrancó con UV en un entorno aislado y reprodujo ambas reglas. También registró una hipótesis y la recuperó desde otro proceso. Se conservó el paquete beta.13 y la ruta fija contiene beta.14.

El ensayo usa entradas controladas. La ejecución de hipótesis abiertas con un modelo dentro de una conversación real de Claude Desktop Free queda por comprobar. [Guía y referencias](descubrimiento.md)

## Aprendizaje local en 0.1.0-beta.13

- Pasaron **75 pruebas**. Las cinco pruebas nuevas comprobaron que una observación repetida no aumenta la evidencia, un tercer caso sin mejora bloquea la consolidación, una regresión retira la estrategia activa, otra estrategia validada puede sustituirla y la pausa se respeta tras reiniciar. También verificaron la selección de distintas sensibilidades ante resultados estables y variables.
- El ejemplo ejecutó comprobaciones HTML locales con dos procesos MCP consecutivos. El primero aprendió de tres formularios y el segundo recomendó el método en otros tres. Ambos métodos aprobaron los tres formularios de evaluación. La base usó nueve ciclos de comprobación y el método aprendido usó seis. El proyecto de control conservó la guía base. El ejemplo usó datos de prueba y cero consultas a proveedores.
- El manifiesto MCPB pasó el validador. Dos compilaciones produjeron el mismo SHA-256. El mismo ensayo de dos procesos pasó con la entrada del paquete y UV en un entorno aislado. La beta.12 se conservó como paquete versionado.

El comportamiento del modelo anfitrión dentro de una conversación real de Claude Desktop Free y el ahorro de turnos o tiempo en tareas de usuarios quedan pendientes de medir. [Diseño, uso y protocolo](aprendizaje-continuo.md)

## Recorrido de escritorio en 0.1.0-beta.12

- El formulario propone NVIDIA al abrirlo en una instalación nueva y permite elegir AMD. Cada ficha enlaza al programa y al portal del proveedor. [NVIDIA Build](https://build.nvidia.com/explore/discover?modal=api-key) · [AMD Token Lab](https://notebooks.amd.com/tokenlab)
- El catálogo consulta los modelos de la cuenta con su clave guardada. Si el proveedor no devuelve un catálogo utilizable, el panel ofrece los modelos sugeridos. El menú de pensamiento o razonamiento aparece cuando Demiurge reconoce ajustes para ese modelo. Una consulta breve comprueba el cambio antes de guardarlo. Un rechazo conserva la configuración anterior.
- El MCPB pasó el validador. Dos compilaciones dieron el mismo SHA-256. UV inició el servidor del paquete en un entorno aislado sin credenciales. El cliente MCP ejecutó la práctica, pidió la guía y guardó un punto de control. La práctica en el navegador registró dos solicitudes simuladas y cero reales.
- En el navegador se probaron el alta de NVIDIA y AMD, ambos catálogos y el guardado de pensamiento intermedio en Nemotron y razonamiento alto en DeepSeek. Dos consultas MCP posteriores reutilizaron los respectivos ajustes. Los proveedores y las claves de este ensayo eran ficticios.
- Pasaron **70 pruebas automatizadas** en Windows. Incluyen la apertura del formulario en un puerto asignado por el sistema, el comportamiento con un puerto HTTP ocupado y el rechazo de un ajuste fallido sin perder el modelo guardado.

El recorrido del paquete beta.12 con cuentas reales y su invocación desde una conversación en Claude Desktop Free quedan pendientes.

## Recorrido de escritorio en 0.1.0-beta.11

- El paquete MCPB incluye la entrada local, el formulario y sus recursos. UV prepara Python y las dependencias para la extensión. [Formato UV de MCPB](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md#uv-runtime-v04)
- El recorrido de escritorio abre un puerto seleccionado por el sistema. Los comandos avanzados de HTTP informan cuando el puerto indicado está ocupado y mantienen la autenticación local. El panel se puede volver a abrir desde el chat.
- La primera práctica usa datos ficticios. AMD queda habilitado para uso directo salvo que autorices el respaldo. Puedes cambiar esta preferencia en el panel sin otra prueba al proveedor.
- La revisión local de un plan informa si una tarea anteriormente verificada volvió a fallar e identifica las comprobaciones dependientes que toca repetir. Las revisiones anteriores conservan la evidencia registrada.

En Windows pasaron **67 pruebas automatizadas**. El validador oficial aceptó el MCPB y una segunda compilación produjo exactamente el mismo SHA-256. UV arrancó la entrada del archivo en un entorno vacío y el protocolo MCP respondió a la guía y a la práctica. Luego el formulario de ese mismo paquete se probó en un navegador con un proveedor AMD simulado. Hizo un único intento de alta y permitió habilitar y deshabilitar el respaldo sin otra llamada.

El servidor HTTP se probó con un puerto ocupado y con uno asignado automáticamente. El ensayo desde una conexión autorizada respondió con cero solicitudes reales. Codex pudo invocar la práctica mediante registro MCP directo en un perfil aislado. El catálogo local de plugins se instaló en ese ensayo, pero la herramienta quedó por comprobar desde ese catálogo.

La prueba conversacional en Claude Desktop Free con beta.11 queda pendiente. Las pruebas del paquete, del formulario y del cliente MCP usaron perfiles y credenciales ficticias.

## Reutilización de FreeTier Pilot

| Referencia | Aplicación en Demiurge |
| --- | --- |
| ECC | Se adaptaron los criterios de aceptación y la detección de regresiones al flujo de trabajo y a las pruebas de conexión. El punto de control ya ofrece continuidad local. |
| Spec Kit | La especificación, el plan y la evidencia siguen usando el flujo existente. |
| TokenEconomizer | Se conserva el piloto separado para clientes que admiten hooks. |
| MCP SDK, Zod y fflate | Se recurrió al SDK de MCP y sus tipos en Python y al empaquetado ZIP de la biblioteca estándar. El MCPB se genera de forma reproducible. |
| WXT, parse5, Acorn y CSSTree | Sus aplicaciones corresponden al panel Chrome y al análisis de artefactos web de FreeTier Pilot. La distribución de Demiurge usa el paquete de escritorio y su guía local. |

[Avisos y licencias](../THIRD_PARTY_NOTICES.md)

## Probado localmente en Windows

- Instalación, carga del menú y generación de configuraciones. Codex CLI 0.167.0 reconoció la configuración stdio y el intérprete de la entrega.
- MCP stdio y MCP Streamable HTTP local. El cliente MCP inicializó ambos transportes y ejecutó la guía. En stdio, `open_setup` abre el formulario de claves mediante el navegador del equipo. La ruta HTTP rechazó el acceso sin clave.
- Chat Completions, Responses y Messages con los SDK oficiales y respuestas controladas. La prueba de streaming recibió el primer fragmento mientras el servidor de prueba retenía el segundo. Otra prueba comprobó el evento de error cuando la conexión de origen se cortó.
- Ollama en modo local con `qwen3:4b-instruct`. Una consulta devolvió texto y contadores. Otra se recibió en 19 fragmentos SSE.
- Práctica del navegador en Edge. Se comprobó la conexión, la selección de modelo, el envío, la lectura de tokens y el ajuste a una pantalla de 390 píxeles.
- Alta en Edge. Se comprobó que el archivo local muestra los enlaces y los pasos, abre el portal indicado y mantiene la prueba del proxy como un paso opcional. El archivo de alta funciona sin formularios, scripts ni peticiones externas al cargar.
- Panel del MCP en Edge con dos proveedores simulados. Se pegaron dos claves de prueba, se recargó la página, se recibió un límite de cuota y la siguiente consulta usó el otro proveedor. También se ejecutó una revisión cruzada y se retiró una clave.
- Práctica de cuotas y aviso de clave equivocada en Edge a 390 píxeles. Los cuatro ejercicios mantuvieron el registro de la instalación intacto. Mover una clave ficticia respetó el contenido de la ficha de destino, enfocó el campo correcto y no generó solicitudes externas ni de escritura.
- Cambio anticipado con una respuesta Groq simulada. La primera consulta informó cero solicitudes diarias restantes. La siguiente saltó Groq y respondió desde el respaldo. La ruta del proxy explicó ambos pasos.
- Resiliencia de AMD Token Lab en la beta.6 con upstream simulado. El alta usó una consulta corta. Un 502 seguido de una respuesta válida hizo dos intentos y respetó la espera informada. Un 503 con una espera larga conservó la pausa y bloqueó el segundo envío. Un timeout local devolvió un error específico sin repetir la consulta.
- Asistencia local de la beta.8. El cliente MCP pidió un plan de web con datos, detectó un fallo repetido y guardó un punto de control que siguió disponible después de cerrar el proceso. Las pruebas comprobaron que la guía conserva la arquitectura existente y que el guardado rechaza formatos conocidos de claves.
- Lanzador Node y paquete `.mcpb`. Se ejecutó el lanzador con el entorno de Demiurge. El paquete Desktop se extrajo en un entorno limpio y UV instaló sus dependencias e inició el servidor.

## Validación con cuentas

Prueba manual reportada por el usuario en Windows con **Claude Desktop, Claude Free y Demiurge MCP 0.1.0-beta.5**.

- `provider_guide` con `exercise="announced"`. El proveedor A se omitió por cuota reportada, el proveedor B respondió en la simulación y el resultado registró una solicitud simulada y cero reales.
- `consult_oracle` con `provider="nvidia"`. NVIDIA NIM respondió «4» a una consulta breve mediante `google/gemma-4-31b-it`. Reportó 44 tokens de entrada, 2 de salida y finalización `stop`. Esto verifica la delegación de una consulta real desde Claude Free a NVIDIA mediante Demiurge.
- Reutilización de la conexión con NVIDIA. En la segunda prueba, `usage_status` mostró `google/gemma-4-31b-it` habilitado y sin pausas. Una nueva llamada a `consult_oracle` respondió «7» y reportó 43 tokens de entrada y 2 de salida. La prueba usó la clave guardada en el alta anterior.

El usuario confirmó que el alta real de **AMD Token Lab** quedó conectada en el panel de la beta.6.

Los proveedores remotos se prueban desde el asistente con el plan, modelo y permisos de cada usuario. El piloto de ahorro en Codex y Claude Code requiere sesiones reales y tareas verificadas. Las capturas simuladas permiten comprobar el cálculo, la integración y el formato del informe. El flujo de GitHub Actions queda preparado para Windows, macOS y Linux cuando publiques el repositorio. [Publicar una versión](publicar.md)

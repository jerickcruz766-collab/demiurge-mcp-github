# Arquitectura de Demiurge

La primera unidad útil es registrar un proveedor y entender una respuesta con su uso de tokens. La delegación y la medición del agente dan continuidad a ese primer paso.

| Componente | Disponible en 0.1.0-beta.9 |
| --- | --- |
| Alta | Enlaces oficiales, fichas para pegar la clave en un panel local y activación de los conectores MCP. |
| Proveedores | OpenRouter, Groq, Gemini, NVIDIA, AMD Token Lab y Ollama. Vertex AI y OpenAI son explícitos con saldo propio. El catálogo conserva el aviso sobre GitHub Models. |
| Secretos | Entrada oculta, variables de entorno y almacenamiento optativo en el almacén de credenciales del sistema. |
| Delegación | Oráculo y Consejo por MCP stdio o Streamable HTTP local. El Oráculo cambia de destino ante límites. El Consejo ofrece opiniones paralelas y revisión cruzada en un máximo de dos llamadas. |
| Consumo | Reserva del intento en SQLite antes de preguntar. Tope local de cinco peticiones en 60 segundos y 25 al día UTC por proveedor remoto. |
| Práctica y explicaciones | Ensayo aislado sin claves y motivos del cambio de proveedor automático. |
| Optimización del agente | Plugin oficial de TokenEconomizer y comparación local para Codex y Claude Code. |
| Proxy | Chat Completions, Responses y Messages de texto con SSE incremental. |
| Visión | El usuario elige una imagen y autoriza su uso mediante un identificador de un solo uso. |
| Instalación | Paquete Python, instalador de Windows, paquete UV para Claude Desktop y configuración para seis clientes. |
| Alta desde Claude Desktop | `open_setup` abre el panel local en un proceso independiente bajo demanda. Comparte el almacén de credenciales y el registro, se apaga tras 20 minutos sin actividad y se reabre en la misma dirección guardada. |
| Ciclo local | Un solo panel por equipo, puerto guardado, candado de instancia, `GET /health` público en loopback y apagado por inactividad real. `demiurge remote/serve` queda fuera de este ciclo. |
| Perfiles de herramientas | `full` (34), `core` (26) y `minimal` (20) mediante `DEMIURGE_TOOL_PROFILE`; el perfil desconocido vuelve a `full`. |
| Asistencia para tareas | `development_guide` selecciona guías y criterios de prueba. Trabaja con fallos resumidos por el agente y puede recomendar un cambio de enfoque. |
| Continuidad | `task_checkpoint` guarda por nombre el objetivo, las decisiones, las comprobaciones y el siguiente paso en SQLite cuando el usuario lo pide. |
| Flujo por especificación | `development_workflow` conserva requisitos, plan, tareas y resultados por revisión. Muestra las preguntas abiertas, los requisitos que faltan en el plan y la próxima tarea que requiere comprobación. |

El Oráculo prefiere Ollama cuando está habilitado. El orden de los demás destinos es OpenRouter, Groq, Gemini, NVIDIA y, si se autorizó, AMD. Ante un límite o falta de saldo, el proveedor entra en pausa y el modo automático consulta al siguiente. La pausa respeta `Retry-After` si el servicio lo informa. Los topes de SQLite son locales y se contabiliza cada intento. Una consulta MCP admite hasta 4 000 caracteres. Las claves y el texto de las consultas quedan fuera de SQLite.

El plugin opcional de TokenEconomizer gestiona los micro-skills, la poda y la detección de bucles en clientes con hooks. En el chat normal, el asistente puede reportar a Demiurge sus intentos fallidos. La guía local devuelve un cambio de enfoque cuando observa repetición. En el MCP, la revisión cruzada divide el presupuesto de salida y pasa solo la pregunta y la primera respuesta al revisor. El proxy ofrece un contrato complementario de texto sin estado para SDK y notebooks. El paquete de escritorio usa el mecanismo oficial de Claude Desktop.

Groq puede informar que la última respuesta dejó su cuota diaria en cero. Demiurge usa ese aviso y la duración publicada por el proveedor para pausar las consultas siguientes. [Fundamentos y verificación](investigacion-cuotas.md)

La biblioteca local usa el proceso de especificar y verificar como referencia de [GitHub Spec Kit](https://github.com/github/spec-kit) y la idea de cambiar de enfoque ante fallos repetidos de [Microsoft TokenEconomizer](https://github.com/microsoft/TokenEconomizer). Sugiere [Open Props](https://github.com/argyleink/open-props) si el diseño requiere variables CSS y enlaza las pruebas de [Playwright](https://playwright.dev/docs/writing-tests). Spec Kit, TokenEconomizer y Open Props usan MIT. Playwright usa Apache-2.0. Son referencias para el asistente y ninguna se incorpora como dependencia de la extensión. El orquestador puede pedir una segunda opinión a los proveedores configurados cuando la tarea lo requiera.

Los puntos de control guardan un resumen local, no el historial del chat. El usuario decide cuándo guardarlo y con qué nombre. Cada entrada admite tres decisiones y tres comprobaciones. La herramienta rechaza patrones de claves conocidos antes de guardar.

El flujo por especificación guarda datos aportados para el trabajo en el mismo SQLite. El agente puede leer una revisión anterior mediante el nombre y el número de revisión. Un cambio en la especificación requiere un plan nuevo, y un cambio del plan requiere volver a comprobar sus tareas. Las revisiones anteriores conservan su evidencia. La revisión del MCP comprueba cobertura y dependencias. El asistente verifica el comportamiento en el proyecto y registra lo que observó.

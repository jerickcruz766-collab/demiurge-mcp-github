# Cambios de Demiurge MCP

## Próxima versión

### Panel local bajo demanda

- Panel local único, encendido al pedirlo desde el asistente, la terminal o el acceso directo. Proceso independiente, dirección guardada y apagado tras 20 minutos sin actividad real.
- Corrección del arranque anterior: el formulario vivía dentro del proceso MCP, `start` abría un puerto aleatorio nuevo y podían coexistir varias instancias. Ahora hay un candado de instancia, un estado efímero y una ruta `GET /health` pública en loopback que solo identifica la aplicación.
- Clave local fuera del HTML y de `/health`. El token efímero viaja en el fragmento de la URL y el estado local se elimina al apagar el panel.
- Separación del sondeo de estado y la actividad real: una pestaña visible ya no mantiene el servidor encendido para siempre. El heartbeat solo se envía tras interacción humana y, si el panel se detiene, la interfaz explica cómo volver a abrirlo.
- Verificación: **315 pruebas ejecutadas** en Windows con el paquete instalado; 16 omitidas por extras opcionales. El panel real obtuvo **100/100** en accesibilidad, buenas prácticas y SEO, sin errores de consola.

### Subagente sin modelo local

- Subagente sin modelo propio: preparación del encargo, recepción de los archivos del agente del cliente, validación de rutas y contenido, escritura, comprobaciones y recibo.
- Perfil de proyecto con lenguajes, manifiestos, frameworks, comandos y convenciones, con caché por huella. El subagente revalida la base y el perfil antes de confirmar.
- Herramientas `project_profile`, `subagent_prepare`, `subagent_submit`, `subagent_status`, `subagent_cancel` y `subagent_undo`, además del prompt `subagent_playbook`.

### Perfiles de herramientas

- Variable `DEMIURGE_TOOL_PROFILE` con tres perfiles: `full` (34 herramientas), `core` (26) y `minimal` (20). Reducción del contexto que el cliente envía en cada turno sin cambiar el código.
- `core` retira auto-mejora, drift y swarm; `minimal` retira además aprendizaje, investigación, descubrimiento, memoria asociativa y exportación.
- Un valor desconocido vuelve a `full`. Las herramientas retiradas siguen en el código y se recuperan al cambiar la variable.

### Actividad y orbe

- Endpoint `GET /panel/activity`, que agrega peticiones, resultados, tokens, proveedores, puntos de control, flujos, subagentes y comprobaciones locales.
- Panel de práctica con el **Registro de actividad** y un orbe 3D en WebGL nativo, con respaldo 2D. La forma se inspira en J.A.R.V.I.S. como referencia visual; el asset no se copia ni se redistribuye.
- Accesibilidad independiente de WebGL: el canvas lleva `role="img"`, un resumen textual y listas alternativas de proveedores y señales.

### Núcleo de auto-mejora y swarm neuronal

- Gate de aceptación con comparación emparejada candidato/referencia, prueba exacta de permutación (2^n para n≤9), cuantil t de Student y corrección de Bonferroni por categoría. Exige `min_cases=5`; por debajo devuelve `needs_more` y no acepta nada.
- Separación del resto del ciclo: `fixtures.py` registra fixtures por SHA-256 con split visto/oculto, `drift.py` resume el desvío de 0 a 100 con escalada acotada y opt-in, y `self_improve.py` encadena proponente, ejecutor y gate con 8 mutaciones por generación y 3 generaciones al día.
- Tablas `self_improve_*` y `drift_events` en el ledger, y cuatro herramientas MCP: `acceptance_check`, `drift_score`, `drift_escalate` y `drift_report`.
- Swarm neuronal en `swarm.py`: neuronas con activación, umbral, peso por rol y periodo refractario, tablero con digest SHA-256, `decide()` limitado a tres propuestas y un verificador inhibidor que es el único que puede marcar `accepted` porque reutiliza el gate. Cuatro herramientas nuevas: `swarm_create`, `swarm_post`, `swarm_status` y `swarm_step`.
- Documentación del diseño y los límites en `docs/nucleo-auto-mejora.md`, `docs/swarm-neuronal.md`, `docs/politicas-proveedores.md` y `docs/integracion-proveedores-conforme.md`.
- NumPy como extra opcional (`[adapters]`) para el shim IA³; el núcleo no lo importa. Su atribución BSD-3-Clause está en `THIRD_PARTY_NOTICES.md`.

### Configuración local

- La configuración local se abre en una ventana independiente, conserva su sesión mientras el panel siga activo y permite copiar desde la propia página un enlace temporal con acceso.
- La página explica cómo volver a abrirse y qué hacer si se accede sin una sesión autorizada; incluye diseño adaptable, foco de teclado y contraste forzado.
- Las siete fichas de proveedores compatibles con clave API aparecen juntas, con el formulario abierto y sin filtro.
- `open_setup` abre una ventana dedicada en Brave, Chrome, Edge o Firefox. La página separa «Abrir otra ventana» de «Copiar enlace».
- La ventana usa una cookie local `HttpOnly` para administrar la sesión sin mostrar el token en el HTML.
- `Abrir_Demiurge.cmd` comprueba si el código fuente instalado cambió y reinstala solo cuando hace falta.

### Compatibilidad

- Dependencia condicional `tomli` para leer `pyproject.toml` en Python 3.10; Python 3.11 y posteriores usan `tomllib` de la biblioteca estándar.
- Arranque del panel sin DNS inverso: `Server.server_bind` usa la dirección literal de loopback y evita bloqueos de `socket.getfqdn()`.
- Flujo **Verify** en Windows, macOS y Linux con Python 3.10 y 3.13, sin cancelaciones en cascada.

## 0.1.0-beta.20 · 4 de diciembre de 2026

- Herramienta MCP `learning_evidence` para inspeccionar estrategias aprendidas, flujos de prueba, recompensas y regresiones sin duplicar el texto privado de la evidencia.
- Instrucciones del servidor para abrir el flujo citado y revisar su evidencia antes de inferir causalidad.
- Revisión documentada de investigación reciente y documentación oficial de OpenAI, Anthropic, Gemini, NVIDIA y AMD; límites explícitos para las funciones aún no probadas.
- MCPB reproducible y verificado. SHA-256: `4065478fc133cd8f897aec1a7fd7a77b3873ce04dd05c28a655a72a85b508b4b`.

## 0.1.0-beta.19 · 3 de diciembre de 2026

- Evidencia local asociada al SHA-256 de cada archivo y reutilización de comprobaciones cuando los bytes y criterios coinciden.
- Revisiones humanas vinculadas a la versión exacta del artefacto.
- Exportación de resúmenes a Demiurge Portátil y reanudación de esperas guardadas con el plazo original.
- Paquete MCPB reproducible y verificado. SHA-256: `49a375c7559a370e89e7466701fe1783394b2a80d335c8effbadcf66a406b014`.

## 0.1.0-beta.18 · 3 de diciembre de 2026

- Instalación por carpeta para OpenCode V1/V2 y Claude Code, con configuración previa preservada.
- Cápsulas de continuidad para Demiurge Portátil y skills opcionales para clientes compatibles.

## 0.1.0-beta.17 · 3 de diciembre de 2026

- Agente local con comprobaciones de archivos paralelas y reanudables, revisión humana pendiente y perfiles opcionales para Codex.

## 0.1.0-beta.16 · 2 de diciembre de 2026

- Memoria separada por carpeta. Los resultados verificados alimentan el proyecto activo sin indicar su nombre en cada tarea.
- Instalación por proyecto para Codex con captura de resultados de pruebas reconocibles. Los informes históricos conservan su fecha y la fuente de la evidencia.
- Selector opcional de carpeta en el paquete de Claude Desktop. El modo general sigue disponible.
- Memoria asociativa, formulación de hipótesis y métodos de diagnóstico que se ajustan a resultados nuevos.
- Inicio guiado sin claves. Para consultas externas opcionales, el formulario incluye catálogos y ajustes conocidos para NVIDIA y AMD.

**Paquete de escritorio** `demiurge-0.1.0-beta.16.mcpb`. El archivo `SHA256SUMS.txt` del mismo lanzamiento permite comprobarlo. El código fuente del paquete está en este repositorio. [Verificación](docs/verificacion.md) · [Preparar un lanzamiento](docs/publicar.md)

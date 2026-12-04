# Demiurge MCP

![Demiurge MCP. Memoria local por proyecto](docs/assets/demiurge-banner.png)

Demiurge es un servidor MCP que reúne las APIs de modelos que tú conectes. Está pensado para quien empieza y usa cuotas gratuitas. Abre el panel, sigue el enlace oficial de un proveedor y pega la clave que creaste. Allí puedes probarla y conectar otra. El modo automático cambia de proveedor cuando se alcanza un límite. El mismo servidor MCP se puede registrar una vez en tu asistente.

**Versión 0.1.0-beta.20.** Demiurge conserva comprobaciones por versión, aprende estrategias locales y permite inspeccionar los flujos que las respaldan con `learning_evidence`. Usa OpenCode, Claude o Codex, o lleva el plan a un chat normal con Demiurge Portátil. [Empieza con tu cliente](docs/planes-y-clientes.md) · [Agente local](docs/agente-local.md) · [Notas de desarrollo y evaluación](docs/notas-de-desarrollo.md)
## Descargas

Consulta [GitHub Releases](https://github.com/jerickcruz766-collab/demiurge-mcp-github/releases) para obtener el instalador de Claude Desktop (`demiurge-0.1.0-beta.20.mcpb`) y su suma SHA-256. El paquete de esta versión también está preparado localmente en `dist/0.1.0-beta.20/` para adjuntarlo al lanzamiento.

[Historial de cambios](CHANGELOG.md) · [Cómo actualizar el repositorio y publicar una versión](docs/publicar.md).

## Empieza en Claude Desktop

1. En Claude, abre **Configuración → Aplicación de escritorio → Extensiones → Configuración avanzada → Instalar extensión**. Selecciona `demiurge-0.1.0-beta.20.mcpb`. Para vincular la memoria, elige la carpeta del proyecto.
2. En un chat nuevo, escribe **«Practiquemos con Demiurge sin clave»**. El ensayo muestra qué ocurre al llegar a un límite sin consultar modelos externos.
3. Cuando quieras conectar una API, escribe **«Abre la configuración de Demiurge»**. Pega la clave únicamente en el formulario que se abre en tu equipo y vuelve al chat cuando veas **Conectado**.

Claude Desktop se encarga del entorno de la extensión. El asistente usa la conexión local y Demiurge elige el puerto del formulario. [Guía de Claude Desktop](docs/clientes.md#claude-desktop-con-claude-free)

Puedes activar la memoria asociativa de un proyecto y pedirle al chat que formule y ponga a prueba una idea. Usa `learning_evidence` para inspeccionar qué flujos respaldan cada estrategia sin duplicar el texto de evidencia. [Memoria del proyecto](docs/memoria-asociativa.md) · [Descubrimiento](docs/descubrimiento.md) · [Notas de desarrollo y documentación reciente](docs/notas-de-desarrollo.md)

## Abre los enlaces oficiales

La página `activa-tus-apis.html` abre directamente en el navegador. Elige un proveedor y sigue su enlace para crear tu propia clave en su portal. La página de alta funciona como archivo local y está incluida en la entrega de la beta. Para generarla desde la instalación:

```text
python -m demiurge guide-web
```

## Panel auxiliar desde el código fuente en Windows

Abre `Abrir_Demiurge.cmd` si tienes [Python 3.10 o superior](https://www.python.org/downloads/). El lanzador detecta tu instalación, prepara el entorno si hace falta y abre el panel con un puerto disponible.

Desde PowerShell puedes abrir el mismo panel con:

```powershell
.\install.ps1
```

También puedes ver una guía y ejecutar la demostración sin una cuenta.

```powershell
.\.venv\Scripts\python.exe -m demiurge setup openrouter --guide-only
.\.venv\Scripts\python.exe -m demiurge demo
```

## Empieza en macOS o Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install '.[mcp,secure]'
.venv/bin/python -m demiurge start
```

En los siguientes ejemplos, ejecuta `demiurge` dentro del entorno que instalaste o reemplázalo por la ruta de Python de ese entorno seguida de `-m demiurge`.

## Haz tu primera consulta

Si instalaste la extensión en Claude Desktop, escribe «Abre la configuración de Demiurge» en un chat. En la ventana local elige el proveedor y pega su clave una vez. [Guía de Claude Free](docs/clientes.md#claude-desktop-con-claude-free)

Abre **Practicar sin clave** para ensayar cuatro situaciones antes de crear una cuenta. El panel usa el mismo enrutador con respuestas y cuotas simuladas. Para las consultas reales en modo automático, el apartado **Cómo eligió proveedor** explica lo que ocurrió con cada destino.

1. En el panel elige un proveedor. **OpenRouter** permite usar `openrouter/free` y **Ollama** permite usar un modelo descargado en tu equipo.
2. Abre el enlace oficial, inicia sesión y crea la clave. Verifica el plan de tu cuenta. Para NVIDIA o AMD, sigue la guía de su programa de desarrolladores desde la misma ficha.
3. Regresa al panel, elige **Conectar mi clave** y pega la clave. Si el panel reconoce el formato de otro proveedor, puedes moverla a la ficha sugerida. Pulsa **Conectar y probar** en la ficha correcta. Demiurge configura el destino y el modelo inicial, realiza una consulta breve y guarda la clave en el almacén de credenciales del sistema. En Linux se requiere un almacén compatible, activo y desbloqueado.
4. Conecta una segunda clave si quieres que el modo automático tenga un respaldo. AMD queda disponible de forma directa y puedes autorizar expresamente que actúe como respaldo con su saldo.

```text
demiurge setup
demiurge ask openrouter --send
demiurge ask ollama --model qwen2.5:1.5b --prompt "¿Qué es un token?"
demiurge status
```

Para la prueba local, descarga el modelo con `ollama pull qwen2.5:1.5b`. La [guía de proveedores](docs/proveedores.md) explica el alta, las cuotas y los errores frecuentes.

## Conecta tu asistente

`demiurge mcp-config CLIENTE` genera la configuración con la ruta absoluta de Python. La [guía de clientes](docs/clientes.md) incluye Codex, Claude Code, Claude Desktop, OpenCode, Gemini CLI y Antigravity.

El [piloto de ChatGPT](docs/clientes.md#chatgpt-free-y-planes-de-pago) incluye un catálogo local para Work de escritorio y un servidor de prueba para guías y práctica sin claves. La compatibilidad con cuentas Free se verifica por superficie.

Pide al asistente que muestre los proveedores con `provider_guide` o los destinos activos con `usage_status`. `consult_oracle` consulta a un proveedor y cambia de destino ante un límite. Con dos proveedores conectados, `consult_council` ofrece dos opiniones en paralelo o, usando `mode="review"`, pide al segundo que revise la primera respuesta. `inspect_visual` usa una autorización generada con `demiurge share-image`.

En el chat de Claude Free puedes pedir «Usa la guía de Demiurge para planear una web con base de datos». `development_guide` propone un primer paso, criterios de prueba y referencias para webs, diseño, automatización y otras tareas. También sugiere un cambio de enfoque ante fallos repetidos reportados por el agente. Pide «Guarda un punto de control llamado inventario» para guardar decisiones, resultados comprobados y el siguiente paso. Pide recuperarlo por el mismo nombre en otro chat. Ambas herramientas funcionan localmente y sin una clave de proveedor. [Evaluación de calidad y uso](docs/evaluacion.md#prueba-de-claude-free)

Si ya tienes una web, pide «Verifica con la guía de Demiurge que el formulario de mi web local guarda un registro de ejemplo». La guía `web_test` te ayuda a elegir qué acción probar, qué resultado observar y qué evidencia guardar si falla. Puedes seguirla con tu navegador o con las pruebas que ya usa el proyecto.

Para un trabajo con varias etapas pide «Con el flujo de Demiurge, empieza un trabajo llamado inventario-local para una web que guarde productos. Aclara lo necesario y dame un plan con pruebas». `development_workflow` guarda requisitos, relaciona las tareas con las pruebas y conserva los resultados observados. El asistente realiza la implementación y las pruebas con sus herramientas habituales. En otro chat pide «Retoma inventario-local con Demiurge y dime qué falta comprobar». Demiurge devuelve un resumen por defecto. El flujo funciona localmente y sin claves de proveedor. [Flujo de referencia de GitHub Spec Kit](https://github.github.com/spec-kit/quickstart.html)

`demiurge disable PROVEEDOR` desactiva un destino. Añade `--forget-key` para borrar su clave del almacén de Demiurge.

## Comprueba si ahorras tokens

El plugin [TokenEconomizer](https://github.com/microsoft/TokenEconomizer) aprende de las sesiones del agente. Demiurge aporta el alta guiada, la delegación opcional y la comparación de tareas emparejadas. Usa `demiurge demo` para ver cómo leer el resultado y el [protocolo de evaluación](docs/evaluacion.md) para repetirlo con sesiones reales.

## Prueba el proxy local

```powershell
$env:DEMIURGE_PROXY_KEY = .\.venv\Scripts\python.exe -m demiurge proxy-key
.\.venv\Scripts\python.exe -m demiurge proxy
```

Abre `http://127.0.0.1:8787`, despliega **Trabajar con mis proveedores** y pega la clave local del proxy. Puedes verla con `$env:DEMIURGE_PROXY_KEY` en la terminal donde la generaste. Este modo está pensado para conectar un programa. Para trabajar con el panel, abre `Abrir_Demiurge.cmd` o usa `demiurge start`. [Ejemplos y referencia de API](docs/api-local.md)

Para preparar el piloto y publicar una versión, sigue [los pasos de entrega](docs/publicar.md).

El [lanzador de Node](bin/demiurge.js) ejecuta una instalación existente de Python. Define `DEMIURGE_PYTHON` si quieres que lance el intérprete de `.venv`. En macOS puedes instalar el intérprete con Homebrew y luego seguir los pasos de Python de esta guía.

## Desarrollo

```text
python -m pip install -e ".[mcp,secure,verify]"
python -m unittest discover -s tests -v
```

Licencia [MIT](LICENSE). Consulta los [créditos de terceros](THIRD_PARTY_NOTICES.md).

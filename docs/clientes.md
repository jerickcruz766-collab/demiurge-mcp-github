# Conectar Demiurge a tu cliente

Para elegir el recorrido por plan, consulta [OpenCode, Claude y ChatGPT](planes-y-clientes.md).

Instala Demiurge o abre `Abrir_Demiurge.cmd` y conecta un proveedor en el panel. En **Usar el mismo MCP en mi asistente**, elige el cliente para obtener el bloque de configuración. El panel y las herramientas MCP comparten los proveedores que habilitaste. También puedes preparar el servidor antes de conectar una clave y usar `provider_guide`.

| Cliente | Comando de configuración | Ubicación o registro |
| --- | --- | --- |
| Codex | `demiurge mcp-config codex` | Agrega el bloque TOML a tu configuración de Codex o usa `codex mcp add` como se muestra abajo. |
| Claude Code | `demiurge mcp-config claude-code` | Usa el comando de alta de Claude Code o pasa el JSON con `claude --mcp-config RUTA_JSON`. |
| Claude Desktop | Instala la extensión `.mcpb` | Disponible con Claude Free. También puedes generar el JSON con `demiurge mcp-config claude-desktop`. |
| OpenCode V1 y V2 | `demiurge install-project --client opencode` o `--client opencode-v2` | Instala la entrada de la versión elegida en `opencode.json` y vincula la carpeta. |
| Gemini CLI | `demiurge mcp-config gemini` | Añade la entrada a `mcpServers` en `~/.gemini/settings.json`. |
| Antigravity | `demiurge mcp-config antigravity` | Usa `.agents/mcp_config.json` para el proyecto o `~/.gemini/config/mcp_config.json` para todos tus proyectos. |

`mcp-config --out` escribe un archivo nuevo. Si el cliente ya tiene configuración, integra el bloque correspondiente y conserva las otras entradas. Las configuraciones generadas lanzan la instalación local y contienen la ruta del intérprete.

El catálogo completo son 34 herramientas. Si el cliente envía el esquema de todas en cada turno, puedes arrancar con el perfil `core` (26) o `minimal` (20) mediante `DEMIURGE_TOOL_PROFILE`. [Perfil de herramientas](perfil-herramientas.md)

## Codex en Windows

Desde la carpeta de Demiurge:

```powershell
$demiurgePython = (Resolve-Path .\.venv\Scripts\python.exe).Path
codex mcp add demiurge -- $demiurgePython -m demiurge mcp
codex mcp list
```

Abre una sesión nueva y revisa `/mcp`. Pide «Usa la herramienta de Demiurge para mostrar el catálogo». El registro anterior configura MCP en Codex. El plugin de optimización se activa por separado en el [piloto](evaluacion.md). [Documentación de MCP en Codex](https://developers.openai.com/codex/mcp)

## ChatGPT Free y planes de pago

El chat normal puede empezar con [Demiurge Portátil](planes-y-clientes.md#chat-normal). Codex local también está incluido en ChatGPT Free, con su cupo de uso. [Planes de Codex](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)

### Work de escritorio con ejecución local

Desde la raíz de Demiurge, con el entorno local instalado, ejecuta:

```powershell
.\.venv\Scripts\python.exe -m demiurge prepare-work
```

Abre o reinicia ChatGPT de escritorio, entra en **Work** con la carpeta del proyecto y elige **Plugins → Demiurge · Desarrollo local → Demiurge local**. Instala el plugin y abre una conversación que ejecute en este equipo. Pide a `@Demiurge local` que ejecute `provider_guide` con `exercise="announced"` y comprueba que devuelve cero solicitudes reales. El plugin lanza la instalación local de Demiurge con el mismo mecanismo de configuración, cuotas y almacenamiento que usan los demás clientes locales.

La prueba requiere una cuenta con Work, el catálogo local y ejecución en el equipo disponibles. Work y Codex comparten el cupo incluido en el plan. Confirma la disponibilidad de estos controles en la cuenta Free antes de anunciar compatibilidad. La publicación de un plugin de escritorio con MCP `stdio` en el directorio público requiere aprobación específica para la organización. [Catálogos locales](https://developers.openai.com/plugins/build/plugins) · [Uso de Work](https://learn.chatgpt.com/docs/pricing) · [Plugins de escritorio](https://developers.openai.com/plugins/deploy/desktop-only)

### Chat normal y Work web

Un mismo plugin remoto del directorio puede exponer herramientas en Chat y Work donde la cuenta tenga acceso. ChatGPT Free puede usar plugins compatibles del directorio. La publicación remota requiere un endpoint HTTPS estable, identidad verificada y revisión. Las pruebas privadas de un MCP personalizado dependen de los permisos del plan. [Plugins en Chat y Work](https://learn.chatgpt.com/docs/plugins) · [Planes de ChatGPT](https://chatgpt.com/pricing/) · [Publicación remota](https://developers.openai.com/plugins/deploy/submission) · [MCP personalizado](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

El piloto expone la guía de desarrollo y la práctica de cambio por cuota. Para probar el contrato con un cliente MCP HTTP local, inicia `demiurge chatgpt-preview` y conéctalo a `http://127.0.0.1:8001/mcp`. El servicio escucha únicamente en este equipo y ofrece herramientas de lectura con cero llamadas a proveedores de modelos. La prueba de aceptación en ChatGPT es encontrar el plugin en Free, invocarlo en Chat y Work por separado y registrar los resultados de guía y simulación. Los planes de pago se validan con la misma prueba.

El acceso a claves, la delegación real y la continuidad de tareas desde la web requieren un diseño de autorización y persistencia por usuario antes de incorporarlos.

## Claude Desktop con Claude Free

1. Abre **Configuración → Aplicación de escritorio → Extensiones → Configuración avanzada**.
2. Elige **Instalar extensión** y selecciona `demiurge-0.1.0-beta.20.mcpb`. Claude Desktop prepara el entorno de la extensión. Usa **Carpeta del proyecto** para vincular la memoria y ejecutar comprobaciones locales de un plan. [Memoria por proyecto](memoria-por-proyecto.md) · [Agente local](agente-local.md)
3. Abre un chat normal y comprueba que aparece **Demiurge** en **+ → Conectores**.
4. Escribe «Practiquemos con Demiurge sin clave. Simula que un proveedor avisa que agotó su cuota». El ensayo debe indicar cero solicitudes reales.

Para conectar APIs, escribe «Abre la configuración de Demiurge». La herramienta `open_setup` abre el panel local en una ventana independiente del navegador, con el nombre **Demiurge · Configuración local**. Elige el proveedor y pulsa **Conectar y probar** tras pegar la clave. Vuelve al chat cuando veas **Conectado**. Tus claves guardadas aparecen como conexiones activas y se reutilizan en el mismo equipo.

El panel vive en su propio proceso local, no dentro del proceso MCP. Por eso sigue disponible aunque cierres el chat o el cliente, se comparte entre Claude, Codex, OpenCode y el acceso directo, y se detiene tras 20 minutos sin actividad real. La siguiente petición de `open_setup`, `open-ui` o el acceso directo lo enciende de nuevo en la misma dirección guardada.

Desde una terminal puedes usar el acceso fijo: `demiurge open-ui` (o `demiurge open-ui --port 8787`) abre el panel en una **dirección estable y guardada** que se reutiliza en las siguientes veces. El comando termina en cuanto deja el panel en segundo plano; la dirección queda escrita en la consola. Si ya había un panel de este equipo, se abre la misma URL en lugar de un puerto nuevo; así es fácil volver a ella desde el historial o un favorito.

La conexión de proveedor se guarda en el almacén local del equipo. El panel se detiene tras 20 minutos sin peticiones reales. El sondeo de estado del panel no cuenta como actividad. Si el panel se detuvo, el navegador explica cómo volver a abrirlo y la siguiente llamada lo despierta en la misma dirección. El botón **Copiar enlace de esta sesión** crea una dirección válida mientras el panel siga activo; no la uses después de que se detenga. Si ya tienes AMD conectado, puedes cambiar entre uso directo y respaldo con **Guardar preferencia de respaldo** sin pegar la clave otra vez.

Para el recorrido independiente del cliente, ejecuta `Abrir_Demiurge.cmd`: instala o reutiliza el entorno local y abre el panel. Al volver a ejecutarlo tras actualizar el repositorio, comprueba los archivos instalados y solo reinstala si cambió el código, la versión o faltan dependencias. El panel queda en segundo plano y se detiene tras 20 minutos sin actividad; vuelve a abrir el acceso para despertarlo. La conexión de proveedor se guarda en el almacén local del equipo.

### Modelos de NVIDIA y AMD

- **NVIDIA NIM** aparece primero como opción recomendada. Pulsa **Crear clave en NVIDIA Build**, inicia sesión y usa **Get API Key**. [Guía oficial de NVIDIA](https://docs.api.nvidia.com/nim/docs/api-quickstart)
- **AMD Token Lab** es opcional. Únete al programa, abre Token Lab e inicia sesión con **AMD AI Developer Program (Global) Login**. Genera la clave desde el portal si tienes acceso. [Programa de AMD](https://developer.amd.com/ai-developer-program/) · [Token Lab](https://notebooks.amd.com/tokenlab)
- Una vez conectado, abre **Elegir modelo → Consultar catálogo**. Si la cuenta devuelve su lista, el menú muestra esos modelos y mantiene el que ya guardaste. Si el catálogo falla, muestra sugerencias que puedes comprobar.
- Cuando el modelo tiene un ajuste conocido de pensamiento o razonamiento, aparece un selector. **Probar y guardar modelo** usa una consulta breve con ese ajuste. Un error deja guardado tu modelo anterior. El modo **Valor del proveedor** envía la petición con sus valores por defecto.

Las guías, los planes, los puntos de control y la práctica de cuotas están disponibles en el chat sin claves de AMD ni NVIDIA. Las consultas que delegas a servicios remotos usan la clave del proveedor que elegiste conectar.

Desde el chat normal también puedes pedir «Usa la guía de Demiurge para planear mi tarea» o «Recupera el punto de control inventario». Estas herramientas requieren la extensión y funcionan con una cuenta Claude Free aunque todavía no hayas conectado proveedores.

### Actualizar la extensión

En **Extensiones → Configuración avanzada → Instalar extensión**, abre el paquete más reciente y confirma el cambio en Claude. En este proyecto, la copia local se ofrece siempre como `dist/claude-desktop/Demiurge-MCP.mcpb`. Cuando tengas el selector abierto, puedes pegar la ruta completa del archivo en **Nombre de archivo**. Las conexiones de NVIDIA, AMD y los demás proveedores se recuperan del almacén local.

Las betas distribuidas como archivos se actualizan manualmente. Claude puede actualizar automáticamente las extensiones que se distribuyen desde su directorio oficial. [Actualizaciones en Claude Desktop](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)

El paquete se instala como archivo. **Instalar extensión sin empaquetar** es la opción para una carpeta de desarrollo. Si prefieres configurar el servidor por JSON, añade el bloque generado a `%APPDATA%\Claude\claude_desktop_config.json` en Windows o `~/Library/Application Support/Claude/claude_desktop_config.json` en macOS. Cierra Claude Desktop por completo y vuelve a abrirlo. [Extensiones de Claude Desktop](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) · [Planes de Claude](https://claude.com/pricing)

## Claude Code

```powershell
$demiurgePython = (Resolve-Path .\.venv\Scripts\python.exe).Path
claude mcp add --transport stdio --scope local demiurge -- $demiurgePython -m demiurge mcp
```

Abre una sesión y usa `/mcp` para comprobar la conexión. [Claude Code](https://code.claude.com/docs/en/mcp)

En macOS o Linux sustituye la ruta de Python por la ruta absoluta de `.venv/bin/python`. Las rutas y formatos de OpenCode y Google se pueden consultar en sus guías. [OpenCode](https://opencode.ai/docs/mcp-servers), [Gemini CLI](https://google-gemini.github.io/gemini-cli/docs/tools/mcp-server.html), [Antigravity](https://antigravity.google/docs/mcp)

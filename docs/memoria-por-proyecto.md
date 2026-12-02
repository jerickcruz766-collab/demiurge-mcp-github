# Memoria automática por proyecto

Demiurge vincula la memoria a la carpeta donde trabaja el cliente. Desde ese momento, los flujos, puntos de control, hipótesis y experiencias pertenecen a esa carpeta. Basta con trabajar en el proyecto. Las comprobaciones registradas durante el trabajo alimentan la memoria sin una revisión inicial del repositorio.

Dos carpetas con el mismo nombre mantienen memorias separadas. Si copias o mueves una carpeta, la instalación puede vincularse a esa nueva ubicación como otro proyecto. Los registros anteriores creados por nombre siguen disponibles en el modo general. El almacén de credenciales y los límites de los proveedores siguen aplicándose a nivel del equipo.

## Codex

Desde la carpeta del proyecto y con Demiurge instalado, ejecuta una vez:

```text
demiurge install-project
```

El instalador prepara el servidor local y los hooks en `.codex`. Conserva las demás entradas y pide resolver una configuración existente de Demiurge si detecta una distinta. Codex decide si carga la configuración del proyecto y cuándo pide revisar los hooks. Esta autorización se hace en Codex para la definición instalada. [Configuración y confianza de hooks de Codex](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

Después, el hook de pruebas aprovecha las llamadas normales que emite Codex. Registra resultados atribuibles a la carpeta en invocaciones reconocibles de `unittest`, `pytest`, `npm test`, `pnpm test`, `yarn test`, `bun test`, `go test`, `cargo test` y `dotnet test`. Usa el código de salida cuando el cliente lo incluye. Para `pytest` y `unittest` también reconoce su resumen final habitual y lo registra como informe del corredor de pruebas. Una salida ambigua, una prueba en curso, una expresión que junta varios comandos o un directorio distinto quedan fuera de esa captura. [Contrato de `PostToolUse`](https://learn.chatgpt.com/docs/hooks#posttooluse)

El registro conserva el tipo de prueba, el resultado, el origen de la evidencia y la fecha. El identificador de la llamada se guarda como huella para evitar duplicados. En la siguiente sesión, si hay historial, Codex recibe un aviso breve de que existe. Cada resultado describe el momento en que se observó. Este recorrido usa solo los eventos de las pruebas que el cliente ya ejecutó y persiste un resumen local.

## Claude Desktop y otros clientes

Al configurar la extensión en Claude Desktop, selecciona **Carpeta del proyecto** una vez. La extensión usará esa carpeta cada vez que el chat invoque a Demiurge. Cuando un flujo registre un resultado, la memoria se actualiza automáticamente y el chat puede recuperar experiencias sin indicar un nombre de proyecto. La captura de comandos fuera de las herramientas de Demiurge se ofrece mediante el hook de Codex. [Opciones de instalación de extensiones de escritorio](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md#user-configuration)

En otros clientes locales, genera la configuración con la carpeta del proyecto. Por ejemplo:

```text
demiurge mcp-config opencode --project-root .
```

Si se instala en modo general sin una carpeta, el servidor muestra ese estado y conserva la posibilidad de trabajar por nombre. Evita deducir la carpeta activa basándose en el directorio donde se instaló la extensión.

## Durante el trabajo

`workspace_context` muestra la carpeta vinculada y, si existen, hasta tres observaciones históricas de pruebas. `brain_memory` y `development_workflow` utilizan esa memoria por defecto en una instalación de proyecto. `learning_memory` puede pausarla. Puedes cambiar a otro proyecto volviendo a configurar la carpeta del servidor. [Cómo se forman y revisan las asociaciones](memoria-asociativa.md)

El ensayo `examples/workspace_replay.py` ejecuta `unittest` sobre dos proyectos de prueba con el mismo nombre. Entrega las salidas reales al adaptador de eventos y comprueba por MCP que cada resultado se conserva en su carpeta. El ensayo usa un almacenamiento temporal y no contacta a proveedores.

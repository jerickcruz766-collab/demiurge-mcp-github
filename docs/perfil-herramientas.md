# Perfil de herramientas

Demiurge expone 34 herramientas MCP cuando usa el perfil completo. En un cliente que envía el esquema de todas las herramientas en cada turno, ese catálogo suma contexto aunque no se use. Dejé tres perfiles para elegir el tamaño sin cambiar el código:

| Perfil | Herramientas | Qué conserva |
| --- | --- | --- |
| `full` | 34 | Todo, incluidos auto-mejora, drift y swarm. Es el valor por defecto. |
| `core` | 26 | Alta, guías, flujos, comprobaciones, continuidad, subagente, memoria de aprendizaje, investigación, descubrimiento, consejo y consulta. |
| `minimal` | 20 | Alta, guías, flujos, comprobaciones, continuidad, subagente, consejo y consulta. |

`core` retira `acceptance_check`, `drift_score`, `drift_escalate`, `drift_report`, `swarm_create`, `swarm_post`, `swarm_status` y `swarm_step`. `minimal` retira además `learning_memory`, `learning_evidence`, `research_method`, `discover_checks`, `brain_memory` y `agent_export`.

El servidor lee la variable `DEMIURGE_TOOL_PROFILE` al arrancar. Un valor desconocido vuelve a `full`.

## Configuración

En Claude Desktop, dentro de `mcpServers.demiurge`:

```json
{
  "command": "C:\\ruta\\python.exe",
  "args": ["-m", "demiurge", "mcp"],
  "env": {"DEMIURGE_TOOL_PROFILE": "core"}
}
```

En Codex:

```toml
[mcp_servers.demiurge]
command = "C:\\ruta\\python.exe"
args = ["-m", "demiurge", "mcp"]
env = { DEMIURGE_TOOL_PROFILE = "core" }
```

En OpenCode:

```json
{
  "mcp": {
    "demiurge": {
      "type": "local",
      "command": ["C:\\ruta\\python.exe", "-m", "demiurge", "mcp"],
      "environment": {"DEMIURGE_TOOL_PROFILE": "core"}
    }
  }
}
```

El perfil se aplica al registrar el servidor. Para volver al catálogo completo, quita la variable o usa `full`. Las herramientas retiradas siguen disponibles en el código: no se borran ni se desinstalan.

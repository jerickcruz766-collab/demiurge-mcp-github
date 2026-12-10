# Subagente sin modelo local

Demiurge actúa como un subagente del agente que ya usa la persona. No piensa con un modelo
propio: prepara el trabajo, aporta un borrador determinista, recibe el contenido del agente
del cliente, lo valida, lo escribe, ejecuta comprobaciones y emite un recibo.

```text
agente del cliente
  ├─ project_profile(refresh=false)
  │    └─ Demiurge analiza estructura, lenguajes, frameworks, comandos y convenciones
  ├─ subagent_prepare(goal, mode, target_files)
  │    └─ Demiurge devuelve plan, contexto, objetivos, límites y prompt
  ├─ el modelo del cliente escribe los archivos declarados
  ├─ subagent_submit(run_id, files, confirm=false)
  │    └─ preview: diffs, hashes, acción y confirm_token
  ├─ subagent_submit(run_id, files, confirm=true, confirm_token)
  │    └─ Demiurge revalida base/perfil, escribe, comprueba y emite recibo
  └─ el agente explica el resultado o corrige
```

Ventajas:

- **Sin clave y sin modelo local.** Usa el modelo que el cliente ya tiene.
- **Ahorra pasos.** El cliente no inventa el plan, las rutas, los límites ni las comprobaciones.
- **Calidad verificable.** El contenido creativo lo aporta el modelo; la aceptación la decide
  Demiurge con checks deterministas.
- **Seguro por defecto.** Solo escribe rutas declaradas, dentro del workspace, con límites de
  tamaño y sin credenciales.

## Herramientas MCP

| Herramienta | Qué hace |
| --- | --- |
| `project_profile` | Analiza el proyecto y cachea el perfil; no ejecuta comandos ni sigue enlaces. |
| `subagent_prepare` | Crea el encargo con contexto de proyecto. Acepta `mode` (`auto`, `scaffold`, `existing`) y `target_files`. No escribe. |
| `subagent_submit` | Previsualiza (`confirm=false`) o escribe (`confirm=true`) y verifica. |
| `subagent_status` | Consulta estado, checks y recibo sin escribir. |
| `subagent_cancel` | Cancela una ejecución pendiente. |
| `subagent_undo` | Revierte los archivos escritos solo si su hash actual coincide. |

También hay un prompt MCP `subagent_playbook` con el protocolo para el agente del cliente.

## Ejemplo

```text
Usuario: "Hazme una landing para mi panadería."

Agente:
  subagent_prepare(goal="Una landing para una panadería", task_type="web")

Demiurge:
  {
    "run_id": "sub-...",
    "status": "waiting_for_host",
    "plan": {"steps": [...], "acceptance": [...], "artifacts": ["index.html", "style.css", "app.js"]},
    "starter_files": {"index.html": "...", "style.css": "...", "app.js": "..."},
    "prompt": "..."
  }

Agente:
  subagent_submit(run_id="sub-...", files={...}, confirm=false)

Demiurge:
  {"preview": true, "files": {"index.html": {"action": "create", ...}}, "confirm_token": "..."}

Agente:
  subagent_submit(run_id="sub-...", files={...}, confirm=true, confirm_token="...")

Demiurge:
  {"status": "completed", "checks": [...], "receipt": {...}}
```

## Ejemplo en un proyecto existente

```text
Usuario: "Añade una función de borrado a la app."

Agente:
  project_profile()
  subagent_prepare(
    goal="Añade una función de borrado",
    mode="existing",
    target_files=["src/app.py", "tests/test_app.py"]
  )

Demiurge:
  {
    "mode_resolved": "existing",
    "profile": {"languages": ["Python"], "frameworks": ["pytest"], ...},
    "targets": [
      {"path": "src/app.py", "action": "modify", "base_sha256": "..."},
      {"path": "tests/test_app.py", "action": "modify", "base_sha256": "..."}
    ],
    "prompt": "..."
  }
```

El agente escribe solo esas rutas. Si el manifiesto o un archivo base cambia entre el
preview y la confirmación, Demiurge devuelve un conflicto y no escribe nada.

## Límites

- Hasta **6 archivos**.
- **64 KiB** por archivo y **256 KiB** en total.
- Solo rutas relativas declaradas en `plan.artifacts` o en `target_files`.
- El perfil escanea como máximo **800 archivos**, **512 KiB** por archivo y **8 MiB** en total.
- Solo texto UTF-8; sin binarios, enlaces simbólicos, rutas absolutas ni `..`.
- Sin credenciales reconocibles.
- Máximo **3 intentos** de escritura por ejecución.
- Las comprobaciones cubren lo declarado: existencia, HTML editorial, JSON, texto y sintaxis
  Python. No demuestran que el diseño sea bueno ni que el código no tenga fallos.

## Seguridad

- El perfil no ejecuta comandos, no lee `.env*` ni claves y no guarda contenido de archivos.
- `target_files` bloquea manifiestos, lockfiles, `.env*`, claves, `node_modules`, `dist`, `build`, `target`, `__pycache__`, workflows, nombres reservados de Windows y colisiones de mayúsculas.
- La escritura se hace con archivo temporal y `os.replace`.
- Antes de sobrescribir, se guarda una instantánea en `.demiurge/snapshots/<run_id>/`.
- `subagent_undo` restaura o borra solo si el hash actual coincide con el que escribió Demiurge.
- El recibo enlaza cada archivo con su SHA-256, `profile_hash` y el resultado de los checks.
- No hay llamadas de red, proveedores ni modelos locales.

## Qué no hace

- No sustituye al agente del cliente para texto libre.
- No ejecuta comandos arbitrarios.
- No crea archivos fuera del workspace.
- No inventa comprobaciones ni acepta un resultado sin pasar por los checks.
- No entrena ni modifica pesos.

# Demiurge MCP

![Demiurge MCP. Memoria local por proyecto](docs/assets/demiurge-banner.png)

Demiurge es un servidor MCP que aprende de las comprobaciones que ya haces. Cada carpeta puede tener su propia memoria. El asistente puede recuperar resultados comprobados, retomar tareas, contrastar hipótesis y cambiar de estrategia cuando llega evidencia nueva.

**Beta 0.1.0-beta.16.** La memoria, las guías y la práctica funcionan en el equipo sin claves de proveedores. Si quieres consultar un modelo externo, puedes conectarlo desde el formulario local. [Cambios de la versión](CHANGELOG.md) · [Privacidad](PRIVACY.md)

## Claude Desktop

1. Obtén `demiurge-0.1.0-beta.16.mcpb` en **Releases** o créalo con el comando de compilación de esta página.
2. En Claude Desktop abre **Configuración → Aplicación de escritorio → Extensiones → Configuración avanzada → Instalar extensión**. Selecciona el archivo y elige **Carpeta del proyecto** para vincular su memoria.
3. Abre un chat y escribe **«Practiquemos con Demiurge sin clave»**. El ejemplo explica qué pasa cuando un proveedor llega al límite sin consumir cuota.

Para conectar un proveedor, escribe **«Abre la configuración de Demiurge»** y pega la clave en el formulario de tu equipo. [Guía de Claude Desktop](docs/clientes.md#claude-desktop-con-claude-free) · [Proveedores](docs/proveedores.md)

## Codex y otros clientes MCP

Instala el paquete con Python 3.10 o posterior. Desde la carpeta donde quieres que aprenda, ejecuta `demiurge install-project`. Codex puede registrar los resultados de las pruebas compatibles que ya ejecuta después de que revises el hook del proyecto una vez. [Instalación por carpeta](docs/memoria-por-proyecto.md) · [Otros clientes MCP](docs/clientes.md)

En Windows, puedes abrir [Abrir_Demiurge.cmd](Abrir_Demiurge.cmd) para preparar el entorno y abrir el panel local. Para usar desde terminal o desarrollar, ejecuta los comandos de la siguiente sección en un entorno virtual de Python.

## Qué puedes hacer

- Retomar una tarea con los requisitos, el siguiente paso y las comprobaciones observadas. [Memoria por proyecto](docs/memoria-por-proyecto.md)
- Aprender qué señales anticipan un resultado y proponer una comprobación cuando cambia el patrón. [Memoria asociativa](docs/memoria-asociativa.md) · [Descubrimiento](docs/descubrimiento.md)
- Comparar respuestas de proveedores conectados y ensayar el cambio por cuota. [API local y ejemplos](docs/api-local.md)

## Compila y verifica

```sh
python -m pip install ".[mcp,secure,verify]"
python -X utf8 -m unittest discover -s tests -v
python -m demiurge pack-mcpb --out demiurge-0.1.0-beta.16.mcpb
```

La beta pasó **85 pruebas automatizadas** en Windows. El paquete de escritorio reprodujo el aislamiento entre proyectos en un ensayo con UV. La verificación conversacional de la beta en Claude Desktop Free y la ejecución de los hooks en una sesión real de Codex siguen pendientes. El repositorio incluye un piloto local para ChatGPT. [Evidencia](docs/verificacion.md) · [Alcance por cliente](docs/clientes.md#chatgpt-free-y-planes-de-pago) · [Evaluación](docs/evaluacion.md)

Licencia [MIT](LICENSE). [Avisos y atribuciones](THIRD_PARTY_NOTICES.md).

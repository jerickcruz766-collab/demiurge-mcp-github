# Demiurge MCP

![Demiurge MCP. Memoria local por proyecto](docs/assets/demiurge-banner.png)

Demiurge es un servidor MCP local y open source (MIT) para preparar, verificar y retomar proyectos con ayuda de un asistente. Las guías, la práctica, la memoria y las comprobaciones locales funcionan sin claves. Si conectas una API, Demiurge reutiliza esa conexión en los clientes compatibles.

## Qué incluye

- Guías paso a paso para elegir un primer hito, conectarte a una API o comprobar una web local.
- Planes con requisitos observables, revisiones y puntos de control por carpeta.
- Memoria local por proyecto, aprendizaje a partir de verificaciones y descubrimiento de comprobaciones.
- Gate determinista de aceptación, fixtures con holdout y recibos de evidencia verificables.
- Núcleo de auto-mejora, swarm neuronal y herramientas MCP para revisar resultados.
- Demiurge Portátil para continuar desde un chat normal sin instalar nada.
- Integración con Claude Desktop, Claude Code, Codex, OpenCode, Gemini CLI y Antigravity.

## Empieza

1. Instala Demiurge o abre `Abrir_Demiurge.cmd`.
2. Prueba el recorrido sin clave con **«Practiquemos con Demiurge sin clave»**.
3. Conecta un proveedor desde el formulario local si quieres consultas reales.
4. Registra el servidor MCP en tu cliente con `demiurge mcp-config` o `demiurge install-project`.
5. Usa el mismo servidor en Claude, Codex u OpenCode.

La guía de clientes y planes está en [docs/planes-y-clientes.md](docs/planes-y-clientes.md). La instalación y el alta están en [docs/clientes.md](docs/clientes.md) y [docs/proveedores.md](docs/proveedores.md).

## Descargas

Consulta [GitHub Releases](https://github.com/jerickcruz766-collab/demiurge-mcp-github/releases) para obtener el instalador de Claude Desktop y su suma SHA-256. El paquete de esta versión también está en `dist/0.1.0-beta.20/`.

[Historial de cambios](CHANGELOG.md) · [Publicar una versión](docs/publicar.md).

## Documentación

- [Clientes y planes](docs/planes-y-clientes.md)
- [Guía de clientes](docs/clientes.md)
- [Proveedores](docs/proveedores.md)
- [Arquitectura](docs/arquitectura.md)
- [Evaluación](docs/evaluacion.md)
- [Verificación](docs/verificacion.md)
- [Agente local](docs/agente-local.md)
- [Memoria por proyecto](docs/memoria-por-proyecto.md)
- [Aprendizaje continuo](docs/aprendizaje-continuo.md)
- [Descubrimiento](docs/descubrimiento.md)
- [Memoria asociativa](docs/memoria-asociativa.md)
- [Núcleo de auto-mejora](docs/nucleo-auto-mejora.md)
- [Swarm neuronal](docs/swarm-neuronal.md)
- [Políticas de proveedores](docs/politicas-proveedores.md)
- [Integración conforme](docs/integracion-proveedores-conforme.md)
- [Notas de la beta.20](docs/notas-release-beta20.md)

## Privacidad y seguridad

Demiurge guarda las claves en el almacén de credenciales del sistema. El formulario local no muestra la clave en el HTML y la sesión se protege con una cookie `HttpOnly`. Las comprobaciones locales no envían archivos ni prompts a un proveedor. Consulta [PRIVACY.md](PRIVACY.md) y [Políticas de proveedores](docs/politicas-proveedores.md).

## Licencia

MIT. Consulta [LICENSE](LICENSE) y [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
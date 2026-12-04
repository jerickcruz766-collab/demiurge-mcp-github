# Notas del parche · Demiurge MCP beta.20

> Versión preliminar. Revisa los límites y requisitos antes de usarla en un proyecto importante.

## Novedades

- `learning_evidence` explica qué flujos locales respaldan una estrategia aprendida e indica recompensas y regresiones.
- Las hipótesis muestran su método, prueba y falsador junto con los flujos donde se probaron.
- La herramienta devuelve referencias a los flujos sin repetir el texto original de evidencia.
- La evaluación documenta cómo comparar aprendizaje habilitado y deshabilitado, vigilar olvido y comprobar aislamiento entre proyectos.
- Pasaron 99 pruebas automatizadas. El MCPB beta.20 se generó dos veces con el mismo SHA-256 y su manifiesto pasó la validación de esquema MCPB.

## Descargas

- `demiurge-0.1.0-beta.20.mcpb`: extensión para Claude Desktop.
- `Demiurge-Portatil.html`: cápsula sin instalación para abrir en un navegador moderno.
- `SHA256SUMS.txt`: sumas SHA-256 para verificar los dos archivos.

## Alcance y límites

Demiurge adapta estrategias locales alrededor de modelos conectados; no cambia sus pesos ni realiza entrenamiento del proveedor. Sus resultados de memoria requieren inspección del flujo fuente y no demuestran causalidad por sí solos. Esta versión no incluye todavía un piloto concluido con principiantes ni soporte probado para Lemonade/Ryzen AI local. Las fuentes y límites de integración se describen en [Notas de desarrollo y evaluación](notas-de-desarrollo.md).

# Notas del parche · Demiurge MCP beta.19

> Version preliminar. Revisa los límites y requisitos antes de usarla en un proyecto importante.

## Novedades

- Vincula las comprobaciones locales al SHA-256 del archivo revisado y reutiliza el resultado solo cuando coinciden el contenido y los criterios.
- Conserva las revisiones humanas asociadas a la versión concreta del artefacto.
- Retoma esperas guardadas con su plazo original y permite continuar el plan mediante Demiurge Portátil.
- Incluye un paquete MCPB reproducible para Claude Desktop.

## Descargas

- `demiurge-0.1.0-beta.19.mcpb`: instalación en Claude Desktop.
- `Demiurge-Portatil.html`: abre localmente en un navegador moderno; no requiere servidor.
- `SHA256SUMS.txt`: sumas SHA-256 para verificar los dos archivos.

La suma esperada del MCPB es `49a375c7559a370e89e7466701fe1783394b2a80d335c8effbadcf66a406b014`.

## Alcance y límites

Demiurge conserva estado y evidencia local para ayudar a continuar tareas. No modifica los pesos del modelo ni garantiza que una hipótesis sea verdadera. Esta versión aún no cuenta con un piloto concluido con principiantes, pruebas con cuentas reales de todos los clientes, evaluación formal de accesibilidad con NVDA ni medición publicada de ahorro. Los resultados simulados no sustituyen esas pruebas.

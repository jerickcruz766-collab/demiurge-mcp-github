# Notas del parche de Demiurge MCP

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

**Paquete de escritorio** `demiurge-0.1.0-beta.16.mcpb`. Usa el archivo `SHA256SUMS.txt` del mismo lanzamiento para comprobarlo. El código fuente del paquete está en este repositorio. [Verificación](docs/verificacion.md) · [Preparar un lanzamiento](docs/publicar.md)

# Demiurge en planes gratuitos y de pago

Elige el cliente con el que ya trabajas. Demiurge guarda el progreso por carpeta y ejecuta las comprobaciones locales sin claves. Los chat y subagentes que uses para interpretar una petición tienen los límites del modelo de ese cliente.

| Cliente | Recorrido gratuito | Recorrido en el plan de pago normal |
| --- | --- | --- |
| OpenCode V1/V2 | Instala el MCP por proyecto y elige un modelo gratuito disponible en tu OpenCode o un modelo local. | El mismo MCP usa el cliente y el modelo que elijas, incluido OpenCode Go cuando esté disponible. [Modelos](https://opencode.ai/docs/models/#free-models) |
| Claude Desktop | Instala el MCPB en Claude Desktop Free y elige la carpeta del proyecto. | Claude Pro usa la misma extensión. [Extensiones locales](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) |
| Claude Code | El plan Claude Free no incluye Claude Code. Usa Claude Desktop Free, OpenCode o Codex local para completar el recorrido gratuito. | Claude Pro incluye Claude Code. Demiurge se registra en `.mcp.json` con alcance de proyecto. [Claude Code en Pro](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan) |
| ChatGPT en modo Chat | Abre Demiurge Portátil y copia la petición al chat de tu cuenta Free. | El mismo recorrido funciona en ChatGPT Plus. El acceso a Work y a plugins depende de la cuenta y los permisos. [Work y Codex](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex) |
| Codex local | Inicia sesión con ChatGPT Free y registra MCP local. El modelo se usa dentro de la cuota del plan. | El mismo cliente funciona con ChatGPT Plus. Codex Cloud tiene requisitos de plan propios. [Disponibilidad de Codex](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) |

## Abre tu proyecto en OpenCode, Claude Code o Codex

Con Demiurge instalado, abre la terminal en la carpeta del proyecto y ejecuta la línea de tu cliente:

```text
demiurge install-project --client opencode --skills
demiurge install-project --client opencode-v2 --skills
demiurge install-project --client claude-code --skills
demiurge install-project --client codex --skills --subagents
```

`opencode --version` te indica qué línea usar. Si ya tienes un `opencode.jsonc`, genera el bloque con `demiurge mcp-config opencode-v2 --project-root .` o su variante V1 y agrégalo al archivo existente. Cada configuración conserva la carpeta elegida y el modelo que ya usas. Abre una sesión nueva y usa `/mcp` en Claude Code o Codex y `/mcps` en OpenCode para comprobar el servidor. En OpenCode V2 para Windows, la lista de MCP puede aparecer vacía mientras arranca la conexión del proyecto. [V1](https://opencode.ai/v1/docs/mcp-servers/#local) · [V2](https://opencode.ai/docs/mcp-servers/#local) · [Incidencia V2 en Windows](https://github.com/anomalyco/opencode/issues/64941)

Las skills del proyecto son `demiurge-plan`, `demiurge-verificar` y `demiurge-continuar`. Ayudan a elegir un primer hito, comprobar un resultado y retomar el trabajo. En clientes compatibles con prompts de MCP, el paquete también las ofrece a través de `project_playbook`. [Claude Code y MCP](https://code.claude.com/docs/en/mcp) · [Skills de OpenCode](https://opencode.ai/docs/skills/)

## Chat normal

1. Abre `Demiurge-Portatil.html` desde la carpeta de la beta o **Abrir Demiurge Portátil** en el panel local. También puedes generar el HTML con `demiurge portable`.
2. Elige un ejemplo o escribe tu objetivo y una forma de comprobarlo. Genera la petición y pégala tú en el chat normal de ChatGPT o Claude.
3. Pega la respuesta JSON en Demiurge Portátil y revisa el siguiente paso. Si quieres conservarla, descarga la cápsula.
4. Para recuperar el borrador en un cliente local, pídele a Demiurge que lo importe o usa `demiurge continue-capsule demiurge-continuacion.json --name mi-objetivo` desde la carpeta. Omitir `--name` permite previsualizar. La importación conserva las propuestas como pendientes, omite los archivos y protege los puntos de control existentes.

Para empezar desde un plan ya guardado, expórtalo con `demiurge agent-export mi-objetivo --out resumen.json` y selecciona el archivo en **Retomar un plan exportado**.

El HTML funciona localmente. Tú eliges qué texto se envía al chat. La integración de un plugin de ChatGPT que use un MCP remoto requiere una publicación aparte. [MCP en ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

## Qué se reutilizó

- **FreeTier Pilot.** Demiurge Portátil adopta los ejemplos de aplicación, marketing y comunidad, el criterio observable y el resumen para cambiar de chat. Demiurge también importa los campos de continuidad de las cápsulas JSON v1 de Pilot. [Repositorio](https://github.com/jerickcruz766-collab/freetier-pilot-github)
- **Anthropic Skills.** `webapp-testing` ya aporta el patrón de prueba observable de la guía web. La licencia Apache 2.0 de esa skill se verificó en el commit que referenciamos. [Procedencia](../THIRD_PARTY_NOTICES.md) · [Licencia de webapp-testing](https://github.com/anthropics/skills/blob/e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/webapp-testing/LICENSE.txt)
- **ECC y Spec Kit.** Las comprobaciones de regresiones y los criterios observables se reutilizan en `demiurge-verificar` y `demiurge-plan`. TokenEconomizer sigue como integración opcional para clientes con hooks compatibles. [Procedencia](../THIRD_PARTY_NOTICES.md)

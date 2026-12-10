# Agente local de Demiurge

Demiurge puede retomar un objetivo guardado, ejecutar las comprobaciones de archivos que hayas autorizado y devolver los pasos que requieren trabajo o una decisión. Lo hace en tu equipo, sin claves ni consultas a proveedores. El asistente con el que conversas interpreta tu petición y prepara el plan, sujeto a las capacidades y límites de su cuenta.

## Prueba con un proyecto

Vincula la carpeta del proyecto al instalar Demiurge en Claude Desktop o [Codex](memoria-por-proyecto.md). En un chat con las herramientas de Demiurge disponibles, adapta este ejemplo a los archivos de tu carpeta.

> Guarda un plan llamado `preparar-publicacion`. Comprueba que exista `README.md` y que `package.json` contenga un objeto JSON. Después, déjame pendiente revisar la página en el navegador. Ejecuta solo esas comprobaciones de archivos con Demiurge y dime qué falta.

El asistente guarda el objetivo y los requisitos con `development_workflow`, vincula cada requisito a una tarea del plan y usa `agent_check` con la revisión actual. Las comprobaciones independientes se ejecutan en paralelo, con hasta tres ejecutores locales. Las que dependen de otras esperan sus resultados. La revisión visual queda como tarea manual y se marca con `verify` una vez observada.

El agente puede comprobar existencia de un archivo regular (`file_exists`), un objeto JSON válido (`json_object`), una frase literal (`contains_text`), enlaces de fragmento con destino dentro de un HTML (`html_links`) y sus cuatro controles editoriales (`html_editorial`). Los controles editoriales piden idioma español, título, un H1 y coincidencia entre el título y el encabezado. Son comprobaciones estáticas del texto. La interacción y el aspecto se comprueban en el navegador.

Las rutas son relativas a la carpeta vinculada. La herramienta devuelve el resultado y una explicación breve sin incluir el contenido de los archivos. Las lecturas se limitan a 1 MiB. Los vínculos y rutas ocultas quedan fuera del recorrido. Para pruebas de contenido, el agente guarda un SHA-256 y reutiliza el resultado cuando coincide la prueba y la versión. La comprobación de existencia solo verifica la presencia del archivo.

Cuando cambien los archivos, puedes volver a comprobar el mismo plan desde un chat nuevo. También puedes ejecutar un plan ya guardado sin abrir el chat, desde la carpeta del proyecto.

```text
demiurge agent-check preparar-publicacion
```

Para esperar hasta diez minutos a que aparezca o cambie un archivo, usa `demiurge agent-check preparar-publicacion --watch 600`. Demiurge vuelve a comprobar cuando cambian los bytes de una entrada seleccionada. Guarda la versión observada y el plazo antes de esperar. Si cierras la terminal, puedes retomar el seguimiento con `demiurge agent-check preparar-publicacion --resume-watch`. Demiurge conserva el plazo original y comprueba si hubo cambios mientras estaba cerrada. La observación activa requiere una terminal abierta. Un cambio en el objetivo o en el plan cierra esa espera y requiere iniciar otra.

Un cambio de versión invalida las revisiones humanas que dependían de ese archivo, aunque los controles estáticos sigan aprobados. Antes de guardar una revisión manual, Demiurge comprueba que los archivos dependientes correspondan a la evidencia vigente. Las observaciones se guardan en el registro local de la carpeta. Un archivo inaccesible o demasiado grande queda como bloqueo. Las acciones externas, como publicar, requieren un recorrido y autorización propios.

Para seguir en otro chat, usa `demiurge agent-export preparar-publicacion --out resumen.json` y carga el archivo en Demiurge Portátil. También puedes pedir `agent_export` al cliente MCP. La cápsula incluye el objetivo, el criterio, el siguiente paso y las huellas de la evidencia, sin los archivos. Cuando editas el objetivo o el criterio en Portátil, los pasos anteriores quedan fuera de la nueva petición y las observaciones se presentan como históricas.

## Qué tomamos como referencia de Dot

OpenAI describe Dot como un asistente persistente, con memoria de responsabilidades, herramientas conectadas, su propio equipo en la nube y capacidad para repartir trabajo, informar avances y pedir una decisión. El 2 de diciembre de 2026 anunció la ampliación a cuentas Plus elegibles. La ejecución de Dot y la delegación consumen los límites de las superficies que las atienden. Consultamos su documentación pública para diseñar este recorrido local de Demiurge. [Dot](https://openai.com/index/introducing-dots/) · [Tareas y memoria](https://learn.chatgpt.com/docs/dots/tasks-and-memory) · [Controles](https://learn.chatgpt.com/docs/dots/controls) · [Disponibilidad](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot)

| Patrón | Aplicación en Demiurge |
| --- | --- |
| Responsabilidades con seguimiento | Objetivo, requisitos, dependencias y resultados en el flujo que ya usa el proyecto. |
| Trabajo independiente | Ejecución paralela de comprobaciones de archivos. Cada una entrega una observación al coordinador. |
| Revisión y decisiones | Resultados verificables, bloqueos explícitos y pasos humanos que conservan su estado. |
| Continuidad | Nueva sesión o ejecución desde la terminal sobre el mismo plan y la misma memoria. |

### Subagentes con un modelo

En Codex o ChatGPT Work, los subagentes pueden explorar o revisar aspectos independientes y devolver sus hallazgos al agente principal. En Codex puedes definir roles por proyecto en `.codex/agents/`. En un cliente que disponga de subagentes, el coordinador puede usar uno para revisar la cobertura del plan y otro para proponer comprobaciones. Cada uno recibe una pregunta y devuelve evidencia o una propuesta. El coordinador guarda observaciones confirmadas con el flujo de Demiurge. Los subagentes de esos clientes usan su propio cupo. Los ejecutores de archivos de Demiurge son código local y no hacen inferencia. [Subagentes de ChatGPT y Codex](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [Orquestación de Agents SDK](https://openai.github.io/openai-agents-python/multi_agent/)

Para añadir a Codex los perfiles opcionales desde la carpeta del proyecto:

```text
demiurge install-project --subagents
```

Abre una sesión de Codex en esa carpeta y pide **«Usa `demiurge_plan_review` y `demiurge_evidence_review` en paralelo para revisar el plan `preparar-publicacion`. Reúne las conclusiones y dime qué hace falta comprobar»**. Ambos perfiles reciben instrucciones para limitarse a consultar el flujo y devolver hallazgos. Las herramientas y permisos siguen los de la sesión principal. Codex elige el modelo disponible para la sesión y aplica su cupo.

## Repositorios evaluados

| Repositorio | Aplicación posible |
| --- | --- |
| [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) · MIT | Su patrón de coordinador y especialistas sirve para futuras tareas con modelos. El recorrido local usa el flujo existente de Demiurge. |
| [LangGraph](https://github.com/langchain-ai/langgraph) · MIT | Su ejecución persistente y los puntos de intervención ayudan a diseñar reanudaciones. Para la beta, basta el historial de revisiones que ya guarda Demiurge en SQLite. |
| [ECC](https://github.com/affaan-m/ECC) · MIT | Continuous Learning V2 ofrece un precedente de capturar señales de tareas y priorizar recuerdos útiles. Demiurge guarda observaciones de comprobaciones en su memoria por proyecto. |
| [gpt-oss](https://github.com/openai/gpt-oss) · Apache 2.0 | `gpt-oss-20b` es un candidato para inferencia sin API de pago en equipos compatibles. La viabilidad depende de la memoria y el rendimiento del equipo. |

La beta implementa estas comprobaciones con código propio y la biblioteca estándar de Python. La API pública de Agents de OpenAI ofrece su propio mecanismo de subagentes. Esta integración de Demiurge usa MCP local y no requiere acceso a Dot ni a esa API. La vista previa de ChatGPT mantiene el recorrido de guía y práctica. El modo que accede a la carpeta se ofrece a través del cliente MCP local. [Subagentes de Agents API](https://developers.openai.com/api/docs/guides/agents-api/multi-agent) · [Clientes de Demiurge](clientes.md)

## Subagente sin modelo local

Demiurge puede preparar el plan, el borrador inicial y las comprobaciones sin usar un modelo local. El agente del cliente aporta el contenido y Demiurge valida, escribe y emite un recibo. Consulta [subagente-sin-modelo.md](subagente-sin-modelo.md).

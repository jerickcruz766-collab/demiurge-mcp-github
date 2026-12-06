# Políticas de proveedores: automatización de interfaces de consumo

Este documento fija qué permiten y qué prohíben las plataformas cuando se automatiza su interfaz web o de escritorio **de consumo**. No es asesoría legal: traduce cláusulas publicadas a decisiones de ingeniería para Demiurge. Los términos pueden cambiar; la fecha y la versión consultadas aparecen en cada sección. Antes de un release, vuelve a leer la fuente y, si hay duda, consulta a un abogado.

**Alcance.** Se refiere a las interfaces de consumo (claude.ai, Claude Desktop, chatgpt.com, la app de ChatGPT, Gemini web y los productos de Meta), no a las APIs oficiales. La distinción es la clave: una API con clave propia es una vía contractual distinta; conducir la sesión de un plan de consumo con un navegador o un script es automatización de la interfaz.

**Verificado el 6 de diciembre de 2026.** Las fechas de vigencia son las que mostraba cada página ese día.

## Tabla resumen

| Plataforma | Automatizar web/escritorio de consumo | Vía oficial permitida |
| --- | --- | --- |
| **Anthropic (Claude)** | **No**, salvo con Anthropic API Key. Prohíbe scraping y el acceso automatizado o no humano. | Claude Desktop como host MCP (uso humano) y Anthropic API con clave propia, regida por los Commercial Terms. |
| **OpenAI (ChatGPT)** | **No**: extracción automática o programática de datos u Output. | OpenAI API con clave propia (Business Terms); app y conectores oficiales dentro del plan. |
| **Google (Gemini)** | **No** para puentes que infrinjan robots.txt o eludan protecciones; también prohíbe jailbreak y prompt injection. | Gemini API de Google AI Studio con clave propia, incluido el nivel gratuito; extensiones oficiales. |
| **Meta** | **No sin permiso previo**, ni siquiera con la sesión iniciada. Prohíbe proxy o recolección de credenciales y tokens. | Interfaz oficial con uso humano; sin API pública para Muse → **no integrable**. |

**Conclusión de la tabla:** la web o el escritorio de consumo no son un endpoint. La vía oficial es una API con clave propia, un conector oficial o un modelo local.

## Anthropic (Claude)

**Documentos:** [Consumer Terms of Service](https://www.anthropic.com/legal/consumer-terms), §3, vigente desde el 8 de octubre de 2025; [Usage Policy (AUP)](https://www.anthropic.com/legal/aup), vigente desde el 12 de noviembre de 2026.

> "To crawl, scrape, or otherwise harvest data or information from our Services other than as permitted under these Terms."
>
> "Except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it, to access the Services through automated or non-human means, whether through a bot, script, or otherwise."
>
> — Consumer Terms of Service, §3

> "Resell, proxy, or otherwise provide access to Claude through unauthorized means, including services that route requests through consumer subscriptions or misrepresent the product or client being used"
>
> — Usage Policy, "Do Not Abuse Our Platform"

**Consecuencia práctica.** Conducir claude.ai o la ventana de Claude Desktop con un bot o un script para enviar prompts y leer respuestas entra en la prohibición. También incurre en ella un "puente" que reutiliza la sesión del plan Free o Pro para servir a otra aplicación: eso es proxy de una suscripción de consumo. La excepción es explícita y estrecha: usar una Anthropic API Key. Ese uso se rige por los Commercial Terms, no por los Consumer Terms. Tener una suscripción de consumo no convierte la sesión en API.

Demiurge dentro de Claude Desktop no automatiza la interfaz: Claude Desktop arranca el servidor MCP local y la persona conversa. Demiurge no abre claude.ai, no lee el DOM, no inyecta eventos, no envía la sesión a terceros y no reenvía la suscripción. Es conforme mientras se mantenga así. Tampoco se comparten credenciales ni se usa la cuenta de otra persona.

## OpenAI (ChatGPT)

**Documento:** [Terms of Use](https://openai.com/policies/terms-of-use/), sección "What you cannot do", vigente desde el 1 de enero de 2026.

> "Automatically or programmatically extract data or Output (defined below)."
>
> "Interfere with or disrupt our Services, including circumvent any rate limits or restrictions or bypass any protective measures or safety mitigations we put on our Services."
>
> — Terms of Use, "What you cannot do"

**Consecuencia práctica.** "Output" se define en los mismos términos como la respuesta que recibes del servicio. Un script que escribe en el compositor de chatgpt.com y lee la respuesta extrae Output de forma programática: es exactamente la conducta prohibida. Lo mismo vale para la app de escritorio de ChatGPT, porque la cláusula cubre el servicio, no solo la web.

También se prohíbe saltarse límites de plan, turnos o medidas antiabot. Un puente que rota cuentas, espera a que se reponga la cuota o imita al navegador para eludir controles agrava la infracción. La API oficial con clave propia se rige por los Business Terms y es la vía para integrar OpenAI en Demiurge. La app oficial y los conectores oficiales que OpenAI habilita en tu plan son otra vía válida, siempre dentro de los límites del plan.

## Google (Gemini)

**Documento:** [Google Terms of Service](https://policies.google.com/terms), sección "Don't abuse our services", vigente desde el 30 de julio de 2026 (versión de país consultada: México).

> "using automated means to access content from any of our services in violation of the machine-readable instructions on our web pages (for example, robots.txt files that disallow crawling, training, or other activities)"
>
> "jailbreaking, adversarial prompting, or prompt injection, except as part of our safety and bug testing programs"
>
> — Google Terms of Service, "Don't abuse our services"

**Consecuencia práctica.** La primera cláusula prohíbe el acceso automatizado que infringe las instrucciones legibles por máquina, como robots.txt. Los mismos términos también prohíben eludir medidas de protección y acceder de forma fraudulenta o engañosa. Un puente que hace ingeniería inversa de RPC internos y tokens de Gemini web no supera ninguna de las dos condiciones. Gemini-Nexus, que usa RPC internos y tokens y además retira marcas de agua, queda fuera; su propio README reconoce que probablemente viola los términos de Google.

La vía oficial es la Gemini API de Google AI Studio con clave propia, incluido su nivel gratuito, con sus términos y cuotas. Las extensiones o apps conectadas oficiales son válidas dentro del plan. No se usa jailbreak ni prompt injection para obtener capacidades que el producto no ofrece; tampoco para "probar" un puente.

## Meta

**Documento:** [Meta Terms of Service](https://www.facebook.com/legal/terms), §3.2, vigentes desde el 1 de enero de 2025. Gobiernan Facebook, Messenger y los demás productos, webs, apps y software de Meta.

> "You may not access or collect data from our Products using automated means (without our prior permission) or attempt to access data you do not have permission to access, regardless of whether such automated access or collection is undertaken while logged-in to a Facebook account."
>
> "You may not proxy, request, or collect Product usernames or passwords, or misappropriate access tokens."
>
> — Meta Terms of Service, §3.2

**Consecuencia práctica.** La cláusula cierra el argumento de "es mi propia cuenta": el acceso automatizado está prohibido incluso con la sesión iniciada. Un puente que controla Chrome con tu perfil, escribe en el compositor y lee la respuesta recoge datos del producto por medios automatizados. La segunda cláusula prohíbe además el proxy o la recolección de credenciales y la apropiación de tokens; reutilizar cookies o la sesión para otro fin queda directamente fuera.

Muse-Chat-MCP hace exactamente eso: Playwright sobre el Chrome del usuario, escribe y lee la conversación, y expone un shim OpenAI-compatible. No hay permiso previo de Meta en este proyecto. Para el uso que necesita Demiurge no hay una API pública documentada; por tanto, se documenta como **no integrable**. El uso humano de la interfaz oficial no se ve afectado.

## Qué sí es conforme

### a) Demiurge como servidor MCP local dentro de Claude Desktop

Es el recorrido principal del proyecto, con Claude Desktop Free como primer caso. Claude Desktop es el cliente; Demiurge se registra como servidor MCP local y expone herramientas. La persona escribe en el chat y decide; Demiurge responde con guías, comprobaciones y puntos de control.

No hay automatización de la interfaz de Claude: no se abre claude.ai, no se inyectan eventos, no se lee el DOM y no se scrapea. Por eso no cae en las prohibiciones: (1) el acceso lo hace la persona a través de la app oficial, no un bot; (2) no hay scraping; (3) no se revende ni se proxea Claude; (4) no se reutiliza la suscripción como backend de otra aplicación.

Condiciones para mantenerlo conforme: no enviar las claves al chat, no usar Demiurge para reenviar prompts a Claude web, no compartir la cuenta y respetar los límites del plan. Las guías, los planes y las comprobaciones locales funcionan sin llamadas externas.

### b) APIs oficiales con clave propia

| Proveedor | Vía | Condición |
| --- | --- | --- |
| **OpenAI** | API oficial, regida por los Business Terms | Clave propia; no se usa la sesión de ChatGPT. |
| **Gemini (Google AI Studio)** | Gemini API, incluido el nivel gratuito | Clave propia; se respetan sus términos y cuotas. |
| **NVIDIA** | API oficial compatible con OpenAI Chat Completions | Clave propia. |
| **AMD** | AMD Token Lab, endpoint oficial | Clave propia; AMD se usa directo. |
| **Groq** | API oficial compatible con OpenAI Chat Completions | Clave propia. |
| **OpenRouter** | API oficial compatible con OpenAI Chat Completions | Clave propia. |

Todas comparten tres condiciones: endpoint oficial, clave del usuario y respeto de cuotas y términos. Que el nivel sea gratuito no elimina los términos. La clave se guarda en el almacén de credenciales del sistema y no aparece en el repositorio, el chat, los logs ni el HTML. La clave propia autoriza al usuario a usar el servicio según sus términos; no autoriza a revender el acceso ni a compartir la cuenta.

### c) Apps y conectores oficiales

Claude Desktop con servidores MCP locales; conectores MCP oficiales de ChatGPT cuando el plan los habilita; extensiones o apps conectadas de Google; la app oficial de cada proveedor. La regla es usar la superficie que el proveedor publica y documenta, dentro de los límites del plan.

Un conector oficial no es un puente web: el proveedor lo autoriza y lo expone. Si el plan no incluye una capacidad, la respuesta es actualizar el plan o elegir otra vía, no eludir el límite. No se hace ingeniería inversa del protocolo ni se simula el cliente.

### d) Modelo local

Ollama y modelos descargados en el equipo. No hay sesión de consumo ni un tercero al que automatizar. Siguen aplicando las licencias del modelo (por ejemplo, las licencias comunitarias de Llama) y las condiciones de la herramienta local. "Local" no significa "sin licencia".

## Puentes web (no conformes)

Los siguientes proyectos son técnicamente interesantes y están documentados en [politicas-proveedores.md](politicas-proveedores.md), pero todos conducen una sesión web de consumo. Por eso **no se integran** en Demiurge: no se incorporan como dependencia, no se arrancan desde el producto, no se ofrecen en el alta y no se usan como destino de inferencia en ninguna ruta soportada.

| Puente | Qué conduce | Cláusula que lo excluye | Estado |
| --- | --- | --- | --- |
| **Agentify** | Pestañas firmadas de ChatGPT, Claude, Gemini, AI Studio, Perplexity y Grok. | Anthropic §3 (acceso automatizado), OpenAI (extracción programática) y Google (automatización contra instrucciones legibles por máquina). | **No integrado.** |
| **Muse-Chat-MCP** | Meta Muse con Playwright sobre el Chrome del usuario; shim OpenAI-compatible local. | Meta §3.2 (acceso o colección automatizada, incluso con sesión iniciada; credenciales y tokens). | **No integrado.** |
| **Gemini-Nexus** | Gemini web mediante RPC internos y tokens; además retira marcas de agua. | Google (robots.txt y elusión de protecciones); el propio README admite una violación probable. | **No integrado; descartado.** |
| **codex-chatgpt-web** | ChatGPT web como modelo nativo en Codex; lee las respuestas. | OpenAI (extracción programática de Output y elusión de límites). | **No integrado.** |

**Nota de alcance.** La decisión es normativa. Si una versión del catálogo conserva una entrada `experimental=True` para `muse` o `agentify`, es legado y no una excepción: no debe presentarse como recorrido conforme ni promoverse en el alta. Que `muse` exponga un shim OpenAI-compatible no cambia el análisis: el shim conduce la web de Muse. Retirar esas entradas del catálogo es un cambio de código separado, fuera de este documento. Las recomendaciones de integración de la investigación citada quedan superadas por esta política.

## Decisión para Demiurge

**Regla:** si un proveedor no expone un endpoint HTTP oficial compatible con OpenAI Chat Completions y una clave propia, se documenta como **no integrable**. No hay excepciones para puentes web.

1. **No construir ni incorporar puentes de web de consumo.** Nada de Playwright, CDP, extensiones o scripts contra claude.ai, chatgpt.com, Gemini web o productos de Meta para obtener respuestas.
2. **Un proveedor entra al catálogo solo con endpoint oficial HTTP compatible con Chat Completions y clave propia del usuario**, o como modelo local.
3. **Si no cumple, se documenta como no integrable.** No se crea adaptador, no se marca como "experimental" para esquivar la regla y no se usa como fallback.
4. **Los MCP y conectores oficiales son integraciones de cliente, no proveedores de inferencia.** Agentify, aunque sea MCP, no es un endpoint Chat Completions y no se integra.
5. **Prohibido el proxy o reventa de suscripciones de consumo**, compartir cuentas, extraer tokens o reutilizar cookies. La clave propia es la única credencial de inferencia.
6. **Antes de añadir un proveedor, registrar la URL de sus términos, la fecha de consulta y la cláusula aplicable** en este documento o en el registro de proveedores.
7. **Si cambian los términos o el endpoint, retirar el proveedor del catálogo y avisar en la guía.** No se mantiene una integración dudosa por inercia.
8. **Mantener el recorrido local sin claves como opción por defecto.** Guías, planes, comprobaciones y práctica no dependen de ningún proveedor.

| Situación | Decisión |
| --- | --- |
| API oficial con clave propia | Integrar. |
| App o conector oficial | Usar como cliente, no como proveedor de inferencia. |
| Modelo local | Integrar. |
| Web de consumo sin API | Documentar como no integrable. |
| Puente que conduce una web de consumo | Rechazar. |

## Checklist de cumplimiento

- [ ] El proveedor tiene un endpoint HTTP oficial compatible con OpenAI Chat Completions, documentado por el propio proveedor.
- [ ] La clave es del usuario, se obtiene en el portal oficial y se guarda en el almacén del sistema; no aparece en el repositorio, el chat, los logs ni el HTML.
- [ ] Los términos aplicables están citados con URL, fecha de consulta y cláusula; se revisó la sección de acceso automatizado, scraping y elusión de protecciones.
- [ ] No hay navegador automatizado, lectura del DOM, ingeniería inversa de RPC, extracción de tokens, reutilización de cookies ni bypass de captchas.
- [ ] No se proxea ni se revende una suscripción de consumo; no se enrutan prompts de Claude, ChatGPT o Gemini a través de la sesión del plan.
- [ ] Se respetan cuotas, rate limits y límites del plan; no se rotan cuentas para eludirlos.
- [ ] Si es app o conector oficial, se usa la superficie publicada y dentro del plan; si no, se actualiza el plan o se elige otra vía.
- [ ] Si no hay endpoint o clave, el proveedor queda como no integrable, sin adaptador ni excepción experimental, y se ofrece modelo local.

## Registro de fuentes

| Plataforma | Documento y sección | URL | Vigencia | Consulta |
| --- | --- | --- | --- | --- |
| Anthropic | Consumer Terms of Service, §3 | [Texto oficial](https://www.anthropic.com/legal/consumer-terms) | 8 de octubre de 2025 | 6 de diciembre de 2026 |
| Anthropic | Usage Policy, "Do Not Abuse Our Platform" | [Texto oficial](https://www.anthropic.com/legal/aup) | 12 de noviembre de 2026 | 6 de diciembre de 2026 |
| OpenAI | Terms of Use, "What you cannot do" | [Texto oficial](https://openai.com/policies/terms-of-use/) | 1 de enero de 2026 | 6 de diciembre de 2026 |
| Google | Terms of Service, "Don't abuse our services" | [Texto oficial](https://policies.google.com/terms) | 30 de julio de 2026 | 6 de diciembre de 2026 |
| Meta | Terms of Service, §3.2 | [Texto oficial](https://www.facebook.com/legal/terms) | 1 de enero de 2025 | 6 de diciembre de 2026 |

Google sirvió la versión de país México; el texto citado es el de esa versión. Las fechas de vigencia pueden cambiar sin que cambie la URL: vuelve a comprobarlas antes de un release.

Este documento no es asesoría legal. Si una cláusula es ambigua para un caso concreto, la decisión por defecto de Demiurge es **no integrar la vía web** y usar API oficial, conector oficial o modelo local. Documentos relacionados: [integracion-proveedores-conforme.md](integracion-proveedores-conforme.md), [politicas-proveedores.md](politicas-proveedores.md) y [planes-y-clientes.md](planes-y-clientes.md).

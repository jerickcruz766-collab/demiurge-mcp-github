# Integración de proveedores conforme a Terms of Service

**Objetivo:** documentar sólo las vías oficiales y compatibles para conectar proveedores de IA a Demiurge, respetando los Terms of Service de cada plataforma y evitando automatización no autorizada de interfaces de consumo web.

---

## 1. Inventario de vías oficiales para cada plataforma free

| Proveedor | Vía oficial | Comentario |
|---|---|---|
| **Claude** | • **Claude Desktop** (versión de escritorio, ya integra Demiurge como servidor MCP local)<br>• **Claude API** (nivel free en Anthropic) | La integración nativa mediante Claude Desktop es la vía soportada. La API free tiene límites de uso pero no requiere navegador. |
| **ChatGPT** | • **App oficial / connectors oficiales** (OpenAI ChatGPT Desktop / extensiones verificadas)<br>• **OpenAI API** (créditos o plan pagado) | No se usa ChatGPT Web directamente. Se prefiere la app oficial o la API con propia clave. |
| **Gemini** | • **Gemini Apps con Extensions / Connected Apps oficiales** (Google AI Studio)<br>• **Gemini API** (free tier en AI Studio) | Se usa la API de AI Studio con clave propia; no se accede a Gemini Web de forma automatizada. |
| **Meta Muse** | • **Solo interfaz oficial** (muse.ai, cuenta propia)<br>• **Sin API pública** | **NO se integra.** No hay API y automatizar su web está prohibido por los Meta Terms (acceso automatizado sin permiso y proxeo de tokens). |
| **NVIDIA** | • **APIs OpenAI-compatibles** (NVIDIA Build, NIM) | Ya usadas en el catálogo (`nvidia` provider). Acceso mediante clave propia. |
| **un proveedor externo / AMD** | • **APIs OpenAI-compatibles** (un proveedor externo Token Lab, AMD Token Lab) | Ya usadas en el catálogo (`amd` provider). Acceso mediante clave propia. |

> **Nota:** Todas las vías que requieren conducir una sesión de navegador (ChatGPT Web, Claude Web, Gemini Web, Meta Muse) **violan los Terms** de su plataforma. Demiurge las documenta como **no integrables** y no las activa como destino de inferencia. Ningún puente externo de web (Agentify, Muse-Chat-MCP, Gemini-Nexus, codex-chatgpt-web) se integra como proveedor.

---

## 2. Cómo encaja Demiurge

Demiurge es un **servidor MCP local**. Dentro de un flujo soportado:

- **Claude Desktop** → Demiurge como servidor MCP local (giá ya incluido). El usuario inicia sesión en Claude Desktop y Demiurge atiende las herramientas MCP locales.
- **ChatGPT** (app oficial o connectors) → Demiurge se usa como cliente MCP que envía peticiones HTTP a sus propios proveedores configurados (OpenAI API, Groq, OpenRouter, etc.).
- **Gemini** (AI Studio) → Igual: Demiurge usa la API Gemini con la clave propia del usuario.
- **Inferencia propia:** Para todos los proveedores que tienen API OpenAI-compatible, Demiurge usa **la clave API del usuario**, nunca una sesión de navegador ajenada. El catálogo (`src/demiurge/catalog.py`) ya contiene los providers con `key_env` y `endpoint` correspondientes (`openrouter`, `groq`, `gemini`, `nvidia`, `amd`, `ollama`, `openai`).

En resumen: Demiurge **no conduce UI web de consumo**; actúa como puente local que reenvía llamadas a APIs propias del usuario o a un modelo local.

---

## 3. Regla de diseño

> **Demiurge NUNCA conduce una UI web de consumo.** Si un proveedor no expone un endpoint HTTP OpenAI-compatible (en 127.0.0.1 o dominio público con clave), **se documenta como no integrable** y no se activa como destino de inferencia automática.

Las **únicas** vías conformes son una API oficial con clave propia o un modelo local. Los puentes que conducen una UI web (`muse`, `agentify`) **no** son una excepción permitida: se documentan como no conformes y quedan desactivados por defecto.

> **Corrección del revisor:** `muse` y `agentify` **también violan los Terms** de sus plataformas (Meta y OpenAI/Google respectivamente): ambos conducen una sesión web y Meta prohíbe explícitamente el acceso automatizado y el proxeo de tokens. Por tanto **no deben considerarse excepciones permitidas**: se quedan documentados como *no conformes* y desactivados por defecto. La única vía conforme es la API oficial con clave propia o un modelo local.

---

## 4. Checklist de cumplimiento (qué revisar antes de añadir un proveedor)

Antes de dar de alta un nuevo proveedor en el catálogo, verificar todos los puntos siguiente:

- [ ] El proveedor tiene **endpoint HTTP OpenAI-compatible** documentado ( `POST /v1/chat/completions` en dominio propio o 127.0.0.1).
- [ ] El proveedor permite usar **clave API propia del usuario** (no requiere sesión de navegador ajena).
- [ ] El proveedor **no viola ToS** de la plataforma (acceso automatizado contra robots.txt, scraping, bots no autorizados, etc.).
- [ ] El proveedor no requiere **ingeniería inversa** de tokens, RPC internos o lógica de navegador no pública.
- [ ] El proveedor tiene **licencia compatible** con la política de reutilización del proyecto (evitar copyleft GPL/AGPL en código incorporado a Demiurge MIT).
- [ ] El punto tiene **pasos de configuración claros** para que el usuario agregue su clave (`key_env`, formulario `open_setup`, etc.).
- [ ] Si el proveedor es **web-only sin API**, se marca `experimental=True` y se documenta fuera de `SIGNUP_PROVIDERS`, como `muse` y `agentify`.
- [ ] El proveedor no desplaza a destinos previos en `DELEGATION_ORDER` sin autorización explícita del usuario.

Si falla cualquiera de los puntos de `[ ]`, el proveedor **no se integra** como destino de inferencia automática; se puede documentar en la guía como "no integrable" o "experimental con limitaciones".

---

## 5. Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| **Violación de ToS al automatizar web de consumo** (ChatGPT, Claude Web, Gemini Web) | Sólo se integran proveedores con API propia o shim local documentado. Se añade aviso en la documentación de que el usuario es responsable del cumplimiento de los ToS. |
| **Filtros anti-bot que rompen la conexión** | Las APIs oficiales (OpenAI, Groq, NVIDIA, AMD, OpenRouter, Gemini AI Studio) tienen límites y rate limits; Demiurge respeta los headers `Retry-After` y los códigos 429/503 con backoff exponencial. |
| **Pérdida de clave o exposición accidental** | Las claves se guardan en el almacén local del sistema (keyring/credenciales Windows) y nunca se comparten en el chat. El formulario `open_setup` usa cookies `HttpOnly` y no muestra el token en HTML. |
| **Cambio de interfaz en proveedor externo (ej. Muse DOM)** | Los proveedores `experimental` (muse, agentify) van último en `DELEGATION_ORDER` y su ruptura no afecta a los providers normales. Se documenta el riesgo de fragilidad DOM. |
| **Rate limits agotan la cuota free** | El `economizer_amd_pilot.py` y el drift monitor (`docs/evaluacion.md`) miden el consumo de tokens por proveedor. El usuario puede configurar `CONSULT_MAX_TOKENS=512` y límite de 3 escaladas por sesión. |
| **Proveedor depende de proceso externo no controlado (Muse-Chat-MCP, Agentify Desktop)** | Estos providers marcan `experimental=True`. Demiurge no los arranca automáticamente; el usuario debe tener el servidor local en marcha (`node muse-server.mjs` o `npx @agentify/desktop mcp`). Se documenta el requisito de tener el puente activo. |

---

**Resumen:** Este documento sienta las bases para añadir nuevos proveedores a Demiurge de forma que se respete siempre la vía oficial, la clave del usuario y los Terms of Service de cada plataforma. Cualquier proveedor sin endpoint HTTP OpenAI-compatible y clave propia se documenta pero **no se integra** como destino de inferencia automática.
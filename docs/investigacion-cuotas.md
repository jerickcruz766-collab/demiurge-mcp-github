# Qué puede simplificar Demiurge para quien empieza

La primera dificultad es entender qué pasó cuando un proveedor deja de responder. La segunda es probarlo sin gastar saldo ni entregar una clave antes de decidir si la herramienta resulta útil.

| Referencia | Qué aplica a Demiurge |
| --- | --- |
| [LiteLLM, cambio de proveedor](https://docs.litellm.ai/docs/proxy/reliability) | Las rutas de respaldo y las reglas para fallos ya existen. Demiurge las expone en el mismo recorrido que aprende una persona sin experiencia. |
| [OpenRouter, selector de modelos gratuitos](https://openrouter.ai/docs/guides/routing/routers/free-router) | Puede elegir modelos gratuitos dentro de OpenRouter. Demiurge añade la ruta entre las distintas cuentas que el usuario decidió conectar. |
| [Stripe, entornos de prueba](https://docs.stripe.com/testing-use-cases) | Separar una práctica del sistema real permite probar tanto el éxito como los errores. El ensayo de Demiurge usa una base temporal y el mismo selector de rutas. |
| [Groq, cabeceras de cuota](https://console.groq.com/docs/rate-limits#rate-limit-headers) | Groq publica solicitudes diarias restantes y duración hasta el reinicio. La aplicación aprende del último éxito y puede omitir la siguiente solicitud sin añadir una llamada de diagnóstico. |
| [OpenRouter, tipos de límites](https://openrouter.ai/docs/api/reference/limits) | Saldo, presupuesto y cantidad de llamadas tienen significados distintos. Un límite de una cuenta o modelo no se puede inferir a partir de la cuota de otro proveedor. |

## Funciones entregadas

**Practicar sin clave** ofrece cuatro ensayos y muestra el resultado de cada destino. El caso de cuota rechazada hace dos solicitudes simuladas. El caso con aviso previo hace una, porque el selector omite el primer destino en pausa. Todas las situaciones muestran cero solicitudes reales.

**Cómo eligió proveedor** muestra la ruta en las consultas reales del modo automático del panel. El protocolo HTTP añade `X-Demiurge-Route` con proveedor, modelo, decisión y motivo. Los resultados de `consult_oracle` incluyen los motivos en MCP. La ruta contiene metadatos operativos.

**Pausa anticipada en Groq** se activa con las dos cabeceras documentadas en una respuesta exitosa. El aviso desaparece al cumplirse el tiempo informado. Las reglas normales de error siguen aplicándose donde falte esa señal. La cuenta y el modelo conservan sus condiciones de facturación propias.

**Aviso de clave en otra ficha** aplica una sugerencia de Gemini. El panel reconoce prefijos documentados de Groq, OpenRouter y NVIDIA en el propio navegador. La persona puede mover la clave a la ficha sugerida antes de hacer la prueba. El aviso también funciona con el panel bloqueado y la acción de mover conserva cualquier clave ya escrita en el destino. [Formato de Groq](https://console.groq.com/docs/production-readiness/security-onboarding) · [Formato de OpenRouter](https://openrouter.ai/docs/api/api-reference/api-keys/create-keys) · [Formato de NVIDIA](https://docs.nvidia.com/nemo/retriever/latest/extraction/ngc-api-key/)

## Cómo verificar el beneficio

En un piloto, pide a una persona nueva que complete una práctica y explique por qué se saltó un proveedor. Luego dale acceso a la guía de alta y mide el tiempo y cuánta ayuda necesita hasta la primera respuesta. Para evaluar el cambio anticipado, verifica dos solicitudes consecutivas con un proveedor de pruebas que devuelva las cabeceras oficiales. La primera debe terminar bien y la segunda debe pasar al respaldo, con un solo intento contabilizado en el primer destino.

Durante el alta, mide cuántas veces alguien pega una clave en otra ficha y cuántas lo corrige antes de probarla. Una clave ficticia con un prefijo documentado basta para comprobar la sugerencia sin activar una cuenta. El formato orienta al usuario. La prueba de conexión verifica si la cuenta y el modelo pueden responder.

El ensayo y el registro de ruta muestran pasos evitados. El ahorro en tokens de sesiones reales requiere el [piloto de evaluación](evaluacion.md).

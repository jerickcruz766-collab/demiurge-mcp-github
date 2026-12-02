# Tu primera clave de API

Una API permite que un programa hable con un servicio. La **clave de API** autoriza las solicitudes de tu programa. Trátala como una contraseña. Pégala en la entrada oculta de Demiurge o usa la variable de entorno del proveedor si ya trabajas con ellas.

| En el menú | Dónde iniciar sesión | Qué debes verificar |
| --- | --- | --- |
| `openrouter` | [OpenRouter API Keys](https://openrouter.ai/settings/keys) | Crea una clave y usa el [modelo `openrouter/free`](https://openrouter.ai/openrouter/free). |
| `groq` | [Groq Console](https://console.groq.com/keys) | Elige un proyecto y crea una clave. Comprueba el plan Free en tu organización y los [límites del modelo](https://console.groq.com/docs/rate-limits). |
| `gemini` | [Google AI Studio API Keys](https://aistudio.google.com/api-keys) | Inicia sesión con Google. Selecciona un proyecto sin facturación y comprueba el [precio del modelo y el uso de datos](https://ai.google.dev/gemini-api/docs/pricing). |
| `nvidia` | [NVIDIA Build](https://build.nvidia.com/explore/discover) | Ingresa al programa de desarrolladores si se solicita. Abre el ejemplo de API alojada, genera una clave y copia el ID del modelo. Consulta las [condiciones de prototipado](https://docs.api.nvidia.com/nim/docs/run-anywhere). |
| `amd` | [AMD Token Lab](https://notebooks.amd.com/tokenlab) | Inicia sesión con tu cuenta de [AMD AI Developer Program](https://developer.amd.com/ai-developer-program/). Consulta saldo, vigencia e ID del modelo. |
| `ollama` | [Descarga de Ollama](https://ollama.com/download) | Ejecuta el servicio, descarga un modelo y activa el [modo local](https://docs.ollama.com/faq). |
| `opencode` | [Descarga de OpenCode](https://opencode.ai/download) | Los modelos gratuitos de OpenCode se seleccionan dentro de su cliente. OpenCode también puede conectarse a Demiurge como cliente MCP. [Disponibilidad de la API](https://opencode.ai/docs/console/api/inference/) |
| `github` | [Aviso oficial de GitHub](https://docs.github.com/en/github-models) | GitHub Models se retiró el 30 de julio de 2026. Para practicar, elige otro proveedor. |
| `vertex` | [Google Cloud Vertex AI](https://console.cloud.google.com/vertex-ai) | Requiere un proyecto con Vertex AI habilitado y créditos o facturación propios. Usa un token de acceso renovable. |
| `openai` | [OpenAI API Keys](https://platform.openai.com/api-keys) | Requiere saldo o facturación propios y un modelo habilitado. |

## Prueba con un proveedor

1. Ejecuta `demiurge setup openrouter` o cambia el nombre por el proveedor que elegiste.
2. Crea la clave desde la página oficial y vuelve a la terminal.
3. Confirma el destino y la pregunta de ejemplo. La prueba hace una petición breve que puede descontarse de tu cuota o saldo.
4. Pega la clave en la entrada oculta. Es normal que la pantalla permanezca vacía al pegarla.
5. Si quieres usarla desde tu editor, habilita la conexión para MCP. Para sustituir una clave, ejecuta `demiurge disable PROVEEDOR --forget-key`, borra su variable de entorno si la usabas y repite el alta. Revoca en el portal cualquier clave que hayas compartido por error.

Para repetir la prueba desde terminal, usa `demiurge ask openrouter --send`. Para NVIDIA y AMD, indica el ID de tu portal con `--model ID`. En Ollama puedes consultar los modelos instalados con `ollama list`.

NVIDIA NIM y AMD Token Lab tienen un modelo inicial. Puedes abrir **Elegir otro modelo** en su ficha si tu portal muestra otro. AMD usa su saldo cuando lo eliges directamente o lo habilitas como respaldo automático. Los [programas de NVIDIA](https://developer.nvidia.com/developer-program) y [AMD](https://developer.amd.com/ai-developer-program/) tienen sus propias condiciones de acceso.

En el panel, **Conectar y probar** envía una consulta corta a AMD Token Lab. Demiurge permite hasta tres minutos de espera de red por intento. Ante HTTP 502, 503 o 504 puede repetir una vez si el proveedor admite una espera breve. Las pausas más largas de `Retry-After` quedan registradas localmente. Ante un 429 o un timeout sin respuesta, espera y revisa el estado del modelo en el portal antes de repetir la consulta.

### Google Cloud y OpenAI

Usa `demiurge setup gemini` para el nivel gratuito de Google AI Studio. Si ya tienes un proyecto de Google Cloud, puedes usar Vertex AI mediante su endpoint global compatible. Elige un modelo habilitado para ese endpoint. [Documentación de Vertex AI](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/migrate/openai/overview)

```powershell
gcloud auth login
$env:DEMIURGE_VERTEX_PROJECT = 'ID_DE_TU_PROYECTO'
$env:GOOGLE_CLOUD_ACCESS_TOKEN = gcloud auth print-access-token
demiurge setup vertex --model 'ID_DEL_MODELO_EN_VERTEX'
```

Para OpenAI, ejecuta `demiurge setup openai --model ID` y consulta las [tarifas de API](https://developers.openai.com/api/docs/pricing). Vertex AI y OpenAI son destinos directos de pago o crédito propio, al margen del Consejo y del proxy automático. Elige un destino gratuito o local en el menú para la práctica de costo cero.

## Interpreta la respuesta

- **Entrada** es el texto procesado para entender la pregunta. **Salida** es lo que genera el modelo. Algunos proveedores incluyen tokens de razonamiento en la salida.
- **401** suele indicar un problema con la clave. Confirma que corresponde al proyecto y proveedor elegidos.
- **403** puede indicar falta de permisos. Revisa el acceso de tu cuenta, región o proyecto.
- **429** indica que alcanzaste un límite. Revisa la consola del proveedor antes de reintentar.
- **Sin dato** indica que ese contador no estaba en la respuesta. `demiurge status` muestra el uso que se pudo contabilizar.

Demiurge cuenta los intentos de esta instalación. El saldo, los límites efectivos y la facturación se consultan en la consola de cada proveedor.

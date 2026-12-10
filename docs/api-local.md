# API y práctica en el navegador

Desde PowerShell en la carpeta del proyecto:

```powershell
$demiurgePython = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:DEMIURGE_PROXY_KEY = & $demiurgePython -m demiurge proxy-key
& $demiurgePython -m demiurge proxy --port 8787
```

Abre `http://127.0.0.1:8787`. En este modo avanzado, despliega **Trabajar con mis proveedores** y pega la clave local del proxy. Si empiezas con Ollama, confirma que descargaste el modelo y que el servicio está en ejecución. Para utilizar los ejemplos desde otra terminal, define allí la misma variable de entorno. `demiurge start` abre el panel autenticado con cambio automático de destino.

| Ruta | Uso |
| --- | --- |
| `GET /v1/models` | Lista los modelos virtuales disponibles. |
| `POST /v1/chat/completions` | Envía mensajes de texto al estilo OpenAI Chat Completions. |
| `POST /v1/responses` | Envía texto por el contrato Responses. Acepta `input`, `instructions` y mensajes de texto. |
| `POST /v1/messages` | Envía texto por el contrato Anthropic Messages. Acepta `messages`, `system` y `max_tokens`. |

Los tres contratos aceptan `stream: true` para transmitir fragmentos del proveedor al llegar. Los contadores aparecen cuando el proveedor los informa. El modelo `demiurge/auto` usa el primer perfil habilitado según la prioridad documentada. Con dos perfiles, `demiurge/council` ofrece una respuesta conjunta de texto en modalidad sin streaming. Puedes seleccionar un destino exacto como `demiurge/ollama` o `demiurge/nvidia`.

Demiurge espera hasta 180 segundos de inactividad de red por intento con NVIDIA y AMD Token Lab. El tiempo de espera se aplica a cada lectura, por lo que una respuesta que sigue enviando datos puede durar más. Si se interrumpe un flujo después de enviar fragmentos, el proxy emite un error y registra el intento como fallido. Puedes repetir la consulta manualmente si el proveedor vuelve a responder.

Si inicias `demiurge proxy --fallback`, las solicitudes automáticas sin streaming pueden pasar al siguiente perfil habilitado ante un límite o fallo transitorio. La misma pregunta puede llegar a más de un destino y cada intento se registra. Con `demiurge/review`, el segundo proveedor revisa la respuesta del primero. Recibe la pregunta y el borrador con un presupuesto acotado. El Consejo y la revisión cruzada son opciones de texto sin streaming.

La API local es de texto y sin estado. Los parámetros de llamadas a funciones, continuidad mediante ID y razonamiento avanzado reciben un error explícito. Para usar un agente como Codex o Claude Code, conecta Demiurge como servidor MCP del cliente. Así cada agente conserva su propia API y su flujo de herramientas. [Clientes MCP](clientes.md)

La clave local se envía como `Authorization: Bearer ...` o `x-api-key`. Puedes ejecutar los SDK con [el ejemplo de Python](../examples/python_clients.py) y la llamada de HTTP de [Node.js](../examples/node_client.mjs).

Para Python, instala el extra `verify` antes de ejecutar el ejemplo. Para C++, compila [el ejemplo](../examples/cpp_client.cpp) con un compilador C++ y libcurl, por ejemplo `g++ examples/cpp_client.cpp -lcurl -o demiurge-client`. En Jupyter puedes abrir [el notebook](../examples/demiurge.ipynb) y ejecutarlo con el kernel local. Define la clave en el entorno desde el que arranques cada cliente.

## MCP por HTTP en la misma máquina

Con la variable de la clave local definida, `demiurge remote --port 8000` abre MCP Streamable HTTP en `http://127.0.0.1:8000/mcp`. Usa la clave como bearer token. El transporte stdio sigue disponible para los clientes de escritorio. Este servidor es explícito y no se apaga por inactividad: queda en primer plano hasta que lo detengas.

HTTP es opcional para clientes que solicitan una dirección. Si puedes introducir una dirección nueva, usa `demiurge remote --port 0` y copia la URL que muestra. Si pediste un puerto concreto y está ocupado, Demiurge avisa y termina para que puedas corregir la configuración. `serve` usa el mismo servidor local. Para Claude Desktop, la extensión se conecta por stdio y abre el panel con un puerto guardado.

## Panel local bajo demanda

`demiurge open-ui` y `demiurge start` ya no mantienen la terminal ocupada: comprueban si el panel está vivo, lo encienden en un proceso independiente si hace falta, abren el navegador y terminan. El panel usa una sola dirección guardada (`setup-port.txt`), un candado de instancia y un estado local efímero. Cualquier entrada —la herramienta `open_setup`, los comandos de terminal o el acceso directo— reutiliza el mismo panel. Se detiene tras 20 minutos sin actividad real; el sondeo de estado no reinicia ese plazo. Al volver a abrirlo, Demiurge lo enciende otra vez en la misma dirección. `GET /health` es público en loopback y solo identifica la aplicación, sin exponer la clave.

## Autorizar una imagen

Con Gemini habilitado mediante el asistente, ejecuta `demiurge share-image gemini ruta.png --send`. Para Ollama indica el modelo visual descargado, como `demiurge share-image ollama ruta.jpg --model MODELO_VISUAL`. Pega el identificador en el chat y pide a tu asistente llamar a `inspect_visual`. Caduca en diez minutos y autoriza una sola lectura del archivo elegido, hacia el destino que especificaste.

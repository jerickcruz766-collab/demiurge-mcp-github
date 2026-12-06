# Swarm neuronal

> Implementación P0 del swarm neuronal local.
> Es un tablero de coordinación local y determinista: no lanza procesos LLM, no usa aleatorio y
> el bucle central no necesita claves ni red. La escalada a un proveedor es opcional.

## 1. Qué es el swarm neuronal

El swarm neuronal traslada un patrón de coordinación multiagente (coordinador, workers con
nombre, verificador y tablero compartido) a una red de neuronas locales. Cada participante es
una neurona con un rol, una activación entre 0 y 1, un peso y un turno refractario. El estado
vive en SQLite, sobrevive al cierre del chat y se reconstruye desde otro proceso.

Roles del tablero:

| Rol | Nombre reservado | Peso | Función en P0 |
| --- | --- | --- | --- |
| `coordinator` | `coordinador` | 1.0 | El método `Board.decide()` hace la coordinación. La neurona existe, pero no ejecuta código propio. |
| `verifier` | `verificador` | 1.5 | Neurona inhibidora: ejecuta el gate determinista y amortigua a los workers cuando rechaza. |
| `monitor` | `monitor` | 0.5 | Neurona reservada de vigilancia. En `swarm.py` no altera el score ni inhibe automáticamente. |
| `worker` | nombre libre | 1.0 | Recibe briefs, ejecuta comprobaciones locales o publica señales que aporta el agente anfitrión. |

Los pesos viven en `ROLE_WEIGHTS` en [`src/demiurge/swarm.py`](../src/demiurge/swarm.py). El
score del coordinador solo suma workers: los pesos de coordinador, verificador y monitor no
entran en la media.

El swarm **no es** un orquestador genérico de modelos. Los workers no generan texto por sí
mismos: ejecutan comprobaciones locales o reciben señales publicadas por el agente anfitrión. El
coordinador hace aritmética y el verificador aplica un gate determinista. Esto mantiene el
bucle central en stdlib pura y sin claves.

## 2. Módulos y archivos

| Ruta | Papel |
| --- | --- |
| [`src/demiurge/swarm.py`](../src/demiurge/swarm.py) | Modelo `Neuron`, tablero `Board`, constantes, `decide()`, `step()`, `verify()`, `escalate()`, digest y `board_id()`. |
| [`src/demiurge/ledger.py`](../src/demiurge/ledger.py) | Tablas `swarm_boards`, `swarm_neurons`, `swarm_messages` y `swarm_steps`; métodos `save_swarm_board`, `load_swarm_board`, `swarm_boards`, `record_swarm_step` y `swarm_steps`. |
| [`src/demiurge/mcp_server.py`](../src/demiurge/mcp_server.py) | Tools MCP `swarm_create`, `swarm_post`, `swarm_status` y `swarm_step`. |
| [`src/demiurge/acceptance.py`](../src/demiurge/acceptance.py) | Gate congelado `accept()` (TAME + permutación emparejada). `GATE_VERSION=2`. |
| [`src/demiurge/fixtures.py`](../src/demiurge/fixtures.py) | Fixtures, `evaluate_candidate()`, `holdout_split()` y validación de holdout. |
| [`src/demiurge/router.py`](../src/demiurge/router.py) | `consult()` para la escalada, con `CONSULT_MAX_TOKENS=512` y reserva de cuota. |
| [`src/demiurge/catalog.py`](../src/demiurge/catalog.py) | Catálogo de proveedores HTTP. No contiene proveedores externos no verificados. |
| [`tests/test_swarm.py`](../tests/test_swarm.py) | Neuronas, tablero, digest y persistencia. |
| [`tests/test_swarm_step.py`](../tests/test_swarm_step.py) | Coordinación, paradas y verificador inhibidor. |
| [`tests/test_swarm_escalation.py`](../tests/test_swarm_escalation.py) | Escalada opt-in, tope de 3 y fallo de cuota. |
| [`tests/test_swarm_tools.py`](../tests/test_swarm_tools.py) | Contrato de las cuatro tools MCP. |
| [`tests/test_swarm_process.py`](../tests/test_swarm_process.py) | Integración por stdio y persistencia entre procesos. |

El diseño completo se describe en este documento.

## 3. Modelo de activación

Constantes de [`src/demiurge/swarm.py`](../src/demiurge/swarm.py):

| Constante | Valor | Uso |
| --- | ---: | --- |
| `SWARM_VERSION` | 1 | Versión del estado y del tablero. |
| `DECAY` | 0.20 | λ de la fórmula de activación. |
| `EMIT_FACTOR` | 0.50 | Factor al emitir una señal. |
| `INHIBIT_FACTOR` | 0.50 | Amortiguación de workers tras un rechazo del gate. |
| `NEURON_THRESHOLD` | 0.50 | Activación mínima para que un worker sea elegible. |
| `DISPATCH_THRESHOLD` | 0.60 | Score mínimo para `dispatch`. |
| `PROBE_THRESHOLD` | 0.30 | Score mínimo para `probe`. |
| `MAX_DISPATCH` | 3 | Workers máximos despachados por turno. |
| `DEFAULT_BUDGET_TURNS` | 8 | Presupuesto por defecto. |
| `MAX_TURNS` | 32 | Presupuesto máximo. |
| `MAX_NEURONS` | 32 | Workers máximos por tablero. |
| `STAGNATION_EPSILON` | 0.001 | Umbral de estancamiento. |
| `MAX_ESCALATIONS` | 3 | Escaladas máximas por tablero. |
| `SWARM_ENV` | `DEMIURGE_SWARM_ON` | Variable de entorno para habilitar la escalada. |

### 3.1 Estímulo

Al publicar un mensaje con `Board.post()`, el destinatario recibe un estímulo:

```text
a ← clip((1 − λ) · a + s)     con λ = 0.20
```

- `kind="brief"` aplica `s = 1.0`; cualquier otro `kind` aplica `s = 0.5`.
- `clip` limita el resultado a `[0, 1]`.
- Si el emisor y el destinatario son la misma neurona, no se aplica estímulo.
- El estímulo se aplica al destinatario, no a todas las neuronas.

`Neuron.stimulate()` implementa esta fórmula. La activación no decae sola en cada paso: el
decaimiento ocurre en el siguiente estímulo, porque el término `(1 − λ)·a` se aplica al valor
anterior.

### 3.2 Emisión y refractario

`Neuron.fire()`:

1. Si `refractory > 0`, decrementa el refractario y no emite.
2. Si la activación es menor que `threshold` (0.50 por defecto), no emite.
3. Si emite, aplica `a ← a · 0.50` y deja `refractory = 1`.

Un worker por debajo de 0.50 no entra en la suma del coordinador y no se marca como
despachado. El refractario dura un turno.

### 3.3 Inhibición

Cuando el verificador rechaza un candidato por una razón distinta de `insufficient_evidence`:

- `verificador.inhibit()` fija su activación a `1.0` y su refractario a `1`.
- Cada worker ejecuta `dampen()`: `a ← a · 0.50`.
- Ninguna mayoría de workers puede revertir el rechazo; el estado del tablero queda
  `rejected`.

## 4. Coordinación: `decide()`

`Board.decide()` es una función determinista. No usa `random`, reloj ni red. El orden de los
workers es siempre alfabético.

```text
ready = workers ordenados por nombre
        con refractory == 0 y activation >= threshold (0.50)

score = Σ(w_i · a_i) / Σ(w_i)   sobre ready
        (0.0 si no hay workers elegibles)

dispatch  si score >= 0.60
probe     si 0.30 <= score < 0.60
stop      si score < 0.30
```

Detalles de implementación:

- El score se calcula con la activación **antes** de disparar. Así un tablero caliente no se
  convierte en un falso `probe` por haber reducido la activación primero.
- En `dispatch`, se disparan como máximo los tres primeros workers en orden alfabético y sus
  nombres se devuelven en `dispatched`.
- En `probe` y `stop`, `dispatched` queda vacío. Aun así, `decide()` llama a `fire()` sobre los
  workers listos para aplicar el refractario y la reducción de emisión.
- `stop` llama a `Board.stop("no_new_signals")` y deja el tablero detenido.
- `decide()` devuelve `decision`, `score` redondeado a 6 decimales, `dispatched` y
  `external_requests: 0`.

`probe` y `dispatch` no publican mensajes por sí mismos: el agente anfitrión decide el
siguiente brief y lo publica con `swarm_post`. El tablero no inventa tareas.

## 5. Verificador inhibidor

El verificador no es un LLM-juez. Es una neurona con peso 1.5 que envuelve el gate congelado de
[`src/demiurge/acceptance.py`](../src/demiurge/acceptance.py).

### 5.1 Firma real

```python
Board.verify(fixture, candidate, *, accept, evaluate, baseline=None) -> dict
```

- `evaluate` es normalmente `fixtures.evaluate_candidate`.
- `accept` es normalmente `acceptance.accept`.
- `baseline` es obligatorio y contiene las puntuaciones holdout del candidato base. No puede
  ser el propio candidato. Si falta, se lanza `ValueError`.
- El resultado incluye `accepted`, `reason` y `score`.

El flujo es:

1. `evaluate(candidate, fixture)` puntúa el candidato contra los casos holdout de la fixture.
2. Se construye `candidate_scores` con la categoría evaluada.
3. Se llama a `accept(candidate_scores, {categoría: baseline}, anchor=...)`.
4. Solo un veredicto `accepted=True` cierra el tablero como aceptado.

### 5.2 Gate determinista

El gate de `acceptance.accept()` tiene estos valores por defecto:

- `GATE_VERSION = 2`.
- `DEFAULT_MIN_CASES = 5`: cada categoría necesita al menos cinco casos emparejados.
- `DEFAULT_PERMUTATIONS = 512`: permutación emparejada de signos; se enumera exactamente
  cuando `2^n <= 512` (n <= 9).
- `DEFAULT_ALPHA = 0.05`, tolerancia `0.05`, semilla `0`.
- Margen con cuantil t de Student y corrección Bonferroni por categoría.
- El gate solo usa fixtures `holdout=True` por defecto; `evaluate_candidate` rechaza una
  fixture que el proponente ya vio. `holdout_split()` separa los casos vistos de los de
  validación.
- No hay voto de workers ni mayoría que pueda sobrescribir el veredicto.

### 5.3 Resultados

| Situación | `gate_verdict` | Estado del tablero | `stop_reason` |
| --- | --- | --- | --- |
| Gate acepta | `accepted` | `accepted` | `gate_accepted` |
| Gate rechaza por categoría, media o significación | `rejected` | `rejected` | `gate_rejected` |
| Menos de `min_cases=5` casos | `insufficient_evidence` | `open` | Sin cambio |
| Candidato o fixture inválidos | No se escribe el veredicto | `open` | Sin cambio; se informa `ValueError` |

En un rechazo normal, el verificador se inhibe y los workers se amortiguan a la mitad. En
`insufficient_evidence` no hay inhibición: el tablero sigue abierto y el siguiente `step()`
decide con las activaciones vigentes. El verificador nunca llama a un proveedor externo.

### 5.4 Integración actual

`Board.verify()` es una función del núcleo, no una tool MCP pública. La tool `swarm_step`
implementada **no** recibe `candidate` ni `fixture_id`; por tanto, hoy no existe un camino MCP
directo desde `swarm_step` hasta `Board.verify()`. El verificador se usa desde código que
inyecta `accept`, `evaluate` y `baseline`, como en
[`tests/test_swarm_step.py`](../tests/test_swarm_step.py). La decisión sobre exponerlo o no
está en la sección 10.1.

## 6. Condiciones de parada

`Board.step()` aplica las paradas en este orden:

| Condición | Resultado |
| --- | --- |
| `status != "open"` | `ValueError`: el tablero cerrado no se reabre. |
| `turns >= budget_turns` | `stop_reason="budget"`; estado `stopped`; no ejecuta el turno. |
| `decide()` devuelve `stop` | `stop_reason="no_new_signals"`; estado `stopped`. |
| Gate final aceptado | Estado `accepted`; `stop_reason="gate_accepted"`. |
| Gate final rechazado | Estado `rejected`; `stop_reason="gate_rejected"`. |

Notas:

- El presupuesto por defecto es 8 y el máximo es 32. `budget_turns=1` permite un turno y el
  segundo paso ya devuelve `budget`.
- `STAGNATION_EPSILON=0.001` documenta el umbral de estancamiento. En la implementación actual,
  la parada por estancamiento se materializa cuando `decide()` elige `stop`; no hay una
  comparación separada de digest entre pasos.
- `Board.stop()` mapea `budget` y `no_new_signals` a `stopped`, `gate_accepted` a `accepted` y
  `gate_rejected` a `rejected`. El tipo `StopReason` también contempla `quota`, pero la
  escalada sin cuota no cierra el tablero: devuelve `reason="quota"` y lo deja abierto.
- Un tablero detenido rechaza `swarm_post` y `swarm_step` con `ValueError`.

## 7. Tools MCP

Las tools están registradas en [`src/demiurge/mcp_server.py`](../src/demiurge/mcp_server.py).
Las firmas reales son:

```python
swarm_create(goal: str, workers: list[str], budget_turns: int = 8,
             project: str | None = None) -> dict

swarm_post(swarm_id: str, sender: str, recipient: str, kind: str,
           payload: dict | None = None, project: str | None = None) -> dict

swarm_status(swarm_id: str, project: str | None = None) -> dict

async swarm_step(swarm_id: str, project: str | None = None,
                 authorized_goal: str = "", provider: str = "",
                 prompt: str = "") -> dict
```

| Tool | Anotaciones | Qué devuelve |
| --- | --- | --- |
| `swarm_create` | `destructiveHint=False`, `openWorldHint=False` | `swarm_id`, `status`, `external_requests: 0` y la lista ordenada de neuronas. |
| `swarm_post` | `destructiveHint=False`, `openWorldHint=False` | `seq`, activación nueva del destinatario y `external_requests: 0`. |
| `swarm_status` | `readOnlyHint=True`, `openWorldHint=False` | Objetivo, estado, `stop_reason`, turnos, `last_score`, `gate_verdict`, neuronas y los últimos 10 pasos. |
| `swarm_step` | `destructiveHint=False`, `openWorldHint=True` | Turno, decisión, score, `dispatched`, `stop_reason`, `external_requests` y, si se intentó, `escalation`. |

Detalles:

- `swarm_create` exige al menos un worker; rechaza nombres duplicados y los nombres reservados
  `coordinador`, `verificador` y `monitor`. Crea las tres neuronas reservadas y una por worker,
  todas con activación 0. El `swarm_id` es un SHA-256 corto (24 caracteres hexadecimales) de
  objetivo + workers.
- Crear otra vez el mismo objetivo con los mismos workers reutiliza el mismo `swarm_id` y
  sobrescribe el estado anterior (upsert en `swarm_boards`).
- `swarm_post` exige que emisor y destinatario existan. El `kind` debe tener entre 1 y 64
  caracteres. Un `brief` estimula con 1.0; otros tipos con 0.5.
- `swarm_status` no escribe y no devuelve el historial completo de mensajes: devuelve las
  neuronas y los últimos 10 pasos de `swarm_steps`.
- `swarm_step` es asíncrona porque puede escalar. Sin `authorized_goal` ni `prompt`, no intenta
  ninguna llamada externa. El `external_requests` de la respuesta es 0 salvo que se haya
  intentado una escalada.
- El parámetro `project` se normaliza con `project_name()` para guardar, pero
  `load_swarm_board()` carga por `swarm_id` sin filtrar por proyecto. Es una limitación de
  aislamiento que se comenta en la sección 10.

## 8. Escalada opt-in

La escalada solo se intenta dentro de `swarm_step`, y solo si se pasan `authorized_goal` o
`prompt`. Requisitos:

1. `DEMIURGE_SWARM_ON=1` en el entorno.
2. `authorized_goal` no vacío y exactamente igual al objetivo del tablero (tras quitar espacios
   en los extremos).
3. Tablero en estado `open`.
4. Menos de `MAX_ESCALATIONS=3` escaladas en ese tablero.
5. `prompt` entre 1 y 4 000 caracteres.
6. Un proveedor habilitado para MCP (o AMD en uso directo, según `router.consult`).

La llamada:

- Usa `router.consult()`, que reserva cuota en el ledger antes de pedir.
- Pasa `max_tokens=512` (coincide con `CONSULT_MAX_TOKENS` en
  [`src/demiurge/router.py`](../src/demiurge/router.py)).
- Hace una sola consulta por paso; no hay reintento ni failover automático dentro del swarm.
- Si falta el opt-in o la autorización, no reserva cuota y devuelve `external_requests: 0`.
- Si falla la cuota o el proveedor, el tablero conserva su estado y sigue abierto. El resultado
  puede ser `reason="quota"` o `reason="consult_failed"`; si hubo intento, el paso registra
  `external_requests: 1`.
- Si se alcanza el tope de 3, devuelve `reason="quota"` sin llamar.
- El detalle se guarda en `swarm_steps` mediante `record_swarm_step()`.

Estados posibles de `escalation`:

| `escalated` | `reason` | Significado |
| --- | --- | --- |
| `false` | `disabled` | Falta `DEMIURGE_SWARM_ON=1`. |
| `false` | `not_authorized` | `authorized_goal` no coincide con el objetivo. |
| `false` | `stopped` | El tablero ya no está abierto. |
| `false` | `quota` | Tope de escaladas o cuota insuficiente. |
| `false` | `consult_failed` | El proveedor falló. |
| `true` | `escalated` | Consulta realizada; incluye `advice` truncada a 1 200 caracteres. |

## 9. Integración con proveedores

**El bucle central del swarm no necesita claves.** `swarm_create`, `swarm_post`,
`swarm_status` y `swarm_step` sin escalada solo usan `Board`, `Ledger` y SQLite. No leen el
almacén de credenciales y no llaman a la red; devuelven `external_requests: 0`. La escalada es
la única puerta de salida y es opt-in.

| Motor | Papel | Cómo se integra | Clave |
| --- | --- | --- | --- |
| un proveedor externo | Motor de razonamiento externo con `effort max` y coste 0. | Adaptador externo/manual; no está en `catalog.py` ni en `DELEGATION_ORDER`. | No se guarda en Demiurge. |
| NVIDIA | Motor de escalada del swarm. | Proveedor `nvidia` del catálogo, `router.consult` y reserva de cuota. El diseño operativo documenta el gateway local a 40 RPM en [`docs/nucleo-auto-mejora.md`](nucleo-auto-mejora.md). | `NVIDIA_API_KEY` mediante el alta existente, si se habilita para MCP. |
| AMD Token Lab | Alternativa de escalada y uso directo. | Proveedor `amd` del catálogo; `router.consult` lo admite en uso directo. | La del alta existente. |
| Muse | Proveedor experimental con shim local. | Proveedor `muse` del catálogo. | Sin clave. |
| Ollama | Modelo local. | Proveedor `ollama` del catálogo. | Sin clave. |

un proveedor externo (effort max, coste 0) y NVIDIA (gateway local 40 RPM) se usan como **motores** de
razonamiento y escalada, no como dependencias del bucle central. La salida de un proveedor externo es material
de consulta: no se ejecuta como instrucción y no se mezcla con el estado del tablero sin pasar
por el agente anfitrión. NVIDIA solo se invoca si el usuario activa un perfil y la escalada;
`swarm_step` usa `provider or "nvidia"` como valor por defecto cuando se escala.

Esta separación mantiene el principio del proyecto: coordinar y verificar es local y gratuito;
la nube aparece solo con autorización, cuota y un proveedor habilitado. La decisión sobre
proveedores externos está en la sección siguiente.

## 10. Decisiones de diseño

### 10.1 ¿`swarm_verify` debe ser una tool MCP pública?

**Decisión: no en esta iteración.** `Board.verify()` se mantiene como función del núcleo, no
como tool pública. La razón es que una tool pública necesitaría un contrato que hoy no existe:

1. **Holdout verificable.** El gate solo tiene sentido si el proponente no vio los casos. Una
   tool que acepte `baseline` o puntuaciones del cliente permitiría fabricar el holdout y
   romper la garantía.
2. **Baseline confiable.** `Board.verify()` exige `baseline` con las puntuaciones holdout del
   candidato base. Ese cálculo debe hacerlo el servidor desde una fixture registrada, no el
   cliente que propone el candidato.
3. **Fuente única de verdad.** `acceptance_check` ya expone el gate determinista para auditar
   puntuaciones, y `swarm_status` muestra `gate_verdict`. Añadir `swarm_verify` duplicaría el
   contrato y abriría dos caminos con reglas potencialmente distintas.
4. **Contrato MCP estable.** La firma implementada de `swarm_step` no recibe `candidate` ni
   `fixture_id`; publicar `swarm_verify` sin resolver antes la selección de fixture, el holdout
   y la persistencia del veredicto sería una tool incompleta.

Condiciones para reconsiderarlo en el futuro:

- Un registro de fixtures que devuelva un `fixture_id` opaco, sin exponer los casos holdout.
- Cálculo de `baseline` en el servidor a partir de un candidato base registrado.
- Verificación de `holdout=True` y `min_cases=5` dentro de la tool, no en el cliente.
- Persistencia del veredicto en `swarm_steps` o en la tabla de auditoría correspondiente.
- Anotaciones de solo lectura y `openWorldHint=False`, porque el gate no llama a proveedores.

Mientras esas condiciones no se cumplan, para auditar puntuaciones sueltas se usa
`acceptance_check`; para el flujo completo, `Board.verify()` desde código o desde una prueba.
Nota: `acceptance_check` tiene `min_cases=3` por defecto; para aplicar el mismo criterio del
swarm hay que pasar `min_cases=5`.


## 11. Límites y riesgos

- **El score mide activación, no calidad.** Un worker con activación alta puede recibir el
  turno aunque su resultado sea malo. La calidad la decide el gate, no la aritmética del
  coordinador.
- **El gate no se ejecuta automáticamente en `swarm_step`.** `Board.verify()` existe y está
  probado, pero la tool MCP actual no recibe candidato ni fixture. Si el agente anfitrión no
  invoca el verificador, el tablero puede coordinar sin verificación final.
- **`acceptance_check` no garantiza procedencia del holdout.** Acepta puntuaciones que envía el
  cliente; es una auditoría determinista de esas puntuaciones, no una prueba de que el
  proponente no vio los casos. El gate del swarm sí usa `evaluate_candidate` con fixture
  holdout, pero solo cuando se le pasa una fixture válida.
- **El `swarm_id` no incluye el proyecto.** `board_id()` calcula SHA-256 de objetivo + workers.
  Dos proyectos con el mismo objetivo y los mismos workers comparten id; `load_swarm_board()`
  carga por id sin filtrar por proyecto. Además, volver a crear ese tablero lo sobrescribe.
- **Aislamiento local, no distribuido.** SQLite y `BEGIN IMMEDIATE` serializan escrituras en un
  equipo. No hay coordinación entre máquinas, ni un demonio en segundo plano: cada paso lo pide
  un cliente.
- **Mensajes sin límite explícito.** El estado del tablero guarda todos los mensajes y el
  digest los incluye. Un tablero con muchos mensajes crece en SQLite y en el coste de
  serialización. `swarm_status` solo muestra los últimos 10 pasos, no el historial completo.
- **La escalada gasta cuota.** Aunque el bucle central sea gratuito, cada escalada reserva
  cuota y puede consumir saldo. El tope es 3 por tablero y 512 tokens de salida, sin reintento
  automático. Un fallo del proveedor puede dejar `external_requests: 1` aunque no haya
  respuesta útil.
- **proveedores externos están fuera de la auditoría automática.** Su uso manual no aparece en
  `swarm_steps` ni en `external_requests`. Son motores externos, no proveedores del swarm.
- **Contenido no confiable.** Los `payload` de los mensajes y el consejo de un proveedor son
  datos, no instrucciones. El gate no inspecciona texto malicioso; el agente anfitrión debe
  tratar esas respuestas como referencia y no ejecutarlas a ciegas.
- **El monitor no inhibe en P0.** La neurona `monitor` existe con peso 0.5, pero `swarm.py` no
  llama a `drift.py` ni cambia la decisión por desvío. Cualquier vigilancia automática queda
  para una fase posterior.

## 12. Pruebas de referencia

- [`tests/test_swarm.py`](../tests/test_swarm.py): creación del tablero, nombre duplicado,
  activación, digest, persistencia y detección de estado corrupto.
- [`tests/test_swarm_step.py`](../tests/test_swarm_step.py): `dispatch`/`probe`/`stop`,
  presupuesto, `no_new_signals`, gate aceptado, rechazo con inhibición e
  `insufficient_evidence`.
- [`tests/test_swarm_escalation.py`](../tests/test_swarm_escalation.py): deshabilitada por
  defecto, objetivo autorizado, 512 tokens, tope de 3 y cuota.
- [`tests/test_swarm_tools.py`](../tests/test_swarm_tools.py): registro y recorrido de las
  cuatro tools MCP.
- [`tests/test_swarm_process.py`](../tests/test_swarm_process.py): servidor MCP por stdio,
  persistencia y parada por presupuesto entre procesos.

Para ejecutar la suite completa se usa el comando del proyecto descrito en
[`README.md`](../README.md), con el paquete instalado antes de la prueba.

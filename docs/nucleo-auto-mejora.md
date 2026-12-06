# Núcleo de auto-mejora de Demiurge

Diseño concreto y factible para que Demiurge piense, recuerde, aprenda y se auto-mejore
**entrenando su propio conocimiento** — prompts, reglas y memoria — sin entrenar los pesos de
Claude/GPT. Todo el bucle corre en CPU (Ryzen 7 5700U, 32 GB RAM) sin GPU. Las únicas llamadas a
la nube son las escalaciones opcionales del drift monitor y de la delegación ya existente, y ambas
respetan la cuota local del ledger.

Fuentes verificadas (arXiv, diciembre de 2026):
- LDV-RSI (2611.40944): loop 100 % local, gate = verificador determinista congelado + test de
  permutación de pares; los gates pooled-sample conservadores atascan el loop en tareas
  heterogéneas → aquí se usa siempre permutación **emparejada**.
- TAME (2611.40416): regla de aceptación con garantías; sin margen la media cae, el
  incumbent-anchor no da garantías → aquí se usan **start/record anchor** + margen sobre ruido.
- Drift Monitor (2612.06122): modelo pequeño puntúa 0-100 y solo escala al modelo fuerte si se
  desvía; en sesiones limpias escala en ~2 % de los pasos.
- NoteTaker (2612.06319): la política de qué retener se aprende del crédito causal de tareas
  posteriores (la recompensa de cada actualización depende solo de tareas posteriores que puede
  influir).
- Mem-∞ (2612.05129): memoria episódica auto-evolutiva; un actualizador acumula experiencia en un
  estado asociativo que remodela el generador por acoplamiento de bajo rango → análogo a las
  aristas rapid/consolidated de `cognition.py` ya existente.
- EWC-IA3 (2612.04849): la geometría del adaptador determina el olvido; IA³ preserva la Fisher
  diagonal y evita el acoplamiento cruzado de LoRA → para la fase 2 se prefiere IA³ en el shim
  NumPy y LoRA solo vía `llama-train`.
- Weight-space edit (2612.05890): en Qwen3.5-0.8B, el 82 % de la ganancia del edit se recupera
  cambiando solo la **configuración de inferencia** → la fase 2 empieza por adaptación "blanda"
  (reasoning/effort/temperatura) y solo toca pesos si el gate determinista lo acepta.

## Principios del diseño

1. **El gate nunca comparte superficie de pérdida con lo que evalúa** (negativo 3 de LDV-RSI):
   el veredicto es una función pura de salida vs fixture, sin LLM-juez. Un LLM local de 32B
   aceptó 8/11 decoys; el gate determinista 0/11.
2. **Sin fixture no hay propuesta**: el proposer solo muta cuando hay evidencia de fallo verbatim
   (negativo 2 de LDV-RSI); los resúmenes solos no bastan.
3. **Garantías por categoría, no medias engañosas** (TAME): tolerancia η, start/record anchor,
   margen sobre ruido de estimación, datos que el proposer no vio.
4. **Cero dependencias nuevas para el bucle central**: stdlib pura (sqlite3, hashlib, statistics),
   como el kernel de LDV-RSI. numpy y llama.cpp son extras opcionales de la fase 2.
5. **Nada automático**: cada mejora se despliega solo si el gate la acepta; el usuario revisa el
   plan (`dry_run`) y puede revertir borrando un sidecar. Los pesos base nunca se modifican.

---

## 1. El loop de auto-mejora

### Módulos

| Módulo | Contenido | Reutiliza |
| --- | --- | --- |
| `src/demiurge/self_improve.py` | Driver del ciclo proposer→executor→gate, máquina de estados, persistencia | `ledger`, `local_checks`, `router` (solo si el executor es remoto) |
| `src/demiurge/acceptance.py` | Regla TAME + test de permutación emparejado (gate congelado) | `statistics`, `hashlib` |
| `src/demiurge/fixtures.py` | Registro de fixtures y cálculo de puntuación por tipo de artefacto | `local_checks`, `discovery.cost` |
| `src/demiurge/executor.py` | Ejecuta un artefacto contra un fixture (local_checks; opcional Ollama) | `local_checks`, `catalog.PROVIDERS["ollama"]` |
| `src/demiurge/proposer.py` | Mutación del artefacto con evidencia verbatim; LLM local o mutador simbólico | Ollama qwen2.5:1.5b (catálogo) o llama.cpp |

### Qué se propone / muta (tres tipos de artefacto)

Cada artefacto es un objeto JSON versionado e inmutable, identificado por su digest SHA-256:

1. **`compaction_prompt`** — el prompt que compacta una sesión/tarea en memoria. Mutaciones:
   reformular una cláusula, reordenar, añadir/quitar una restricción, acortar/alargar. Lo consume
   `memory_consolidate` y `development_workflow`. Es el objeto equivalente al prompt de compactación
   de LDV-RSI.
2. **`diagnostic_policy`** — el orden de comprobaciones y reglas condicionales de
   `discovery.generate`. El loop lo propone por mutación (no solo por DP) para poder aplicar TAME.
   Puntuación: `1 − cost/max_cost` usando `discovery.cost`.
3. **`verification_strategy`** — qué checks ejecutar y con qué fixture (por ejemplo cambiar el
   texto esperado de `contains_text` o una expectativa de `html_editorial`). Puntuación: recall de
   detección de fallo sobre casos donde el fixture esperaba `failed`, penalizado por coste.

### El ciclo

```
┌────────────┐   evidencia verbatim (últimos fallos del gate)
│  proposer  │ ────────────────────────────────────────────────►  muta
└─────┬──────┘                                                      │
      │  artefacto candidato + parent_generation                    ▼
      ▼                                                   ┌─────────────────────┐
┌────────────┐  eval_set = fixtures que el proposer NO vio │  acceptance_check   │
│  executor  │ ───────────────────────────────────────────►│  (gate congelado)   │
└─────┬──────┘   salida vs fixture (local_checks)           │  TAME + permutación │
      │                                                      └─────────┬───────────┘
      └────────────── resultado por caso (score por categoría)         │ veredicto
                                                                       ▼
                                                            ┌─────────────────────┐
                                                            │ acepta → deploy     │
                                                            │ rechaza → archivo   │
                                                            │ (nunca despliega    │
                                                            │  un candidato que   │
                                                            │  el gate rechazó)   │
                                                            └─────────────────────┘
```

**Proposer**: Ollama `qwen2.5:1.5b` (ya en `catalog.PROVIDERS["ollama"]`, sin clave) o un
Qwen3.5-0.8B Q8 vía llama.cpp. Entrada del prompt: el artefacto vigente + los **fallos verbatim**
del archivo del gate (caso, fixture, salida observada, esperada) + presupuesto de mutación
(≤ 3 cambios). Temperatura 0.9, salida acotada a JSON. En esta CPU, una mutación son pocos
segundos; un ciclo completo ≈ 15-25 min, consistente con los ~21 min de LDV-RSI.

**Executor**: pura función local. Para `diagnostic_policy` y `verification_strategy` no hay
inferencia: `local_checks.inspect_file`/`check_content` y `discovery.cost` sobre artefactos del
espacio de trabajo o de `self_improve_fixtures`. Para `compaction_prompt` se ejecuta la
compactación con el mismo modelo local fijado (seed fija, temperatura baja) y se puntúa la salida
contra el fixture con `contains_text`/`json_object`/`html_links`.

**Verificador determinista (gate)** — `acceptance.py`, `GATE_VERSION = 1`, función pura:

```python
def accept(candidate_scores: dict, anchor: dict, tolerances: dict,
           *, z: float = 1.65, alpha: float = 0.05, min_cases: int = 3) -> Verdict
```

1. Por cada categoría `c` con `n_c` casos emparejados: diferencias `d_i = cand_i − base_i`,
   media `d̄_c`, desviación `σ̂_c`.
2. **Test de permutación emparejado** (LDV-RSI, evita el sesgo pooled-sample): B = 512 permutaciones
   de signos de las `d_i`; `p = (1 + #(d̄* ≥ d̄)) / (B + 1)`. Se acepta solo si `p ≤ 0.05`.
3. **Margen TAME**: `margin_c = z · σ̂_c / √n_c`. El promedio no puede caer: se exige
   `d̄ − margin ≥ 0` (media global) — el margen es lo que evita la caída de media (TAME).
4. **Anchors por categoría**:
   - start anchor: `cand_c ≥ start_c − η_c` (nunca se despliega un estado que caiga por debajo del
     nivel inicial más la tolerancia).
   - record anchor: `cand_c ≥ record_c − η_c` (conserva el mejor nivel alcanzado por categoría).
   - **incumbent anchor NO se usa** (no da garantías; las pérdidas se acumulan).
5. Datos de evaluación: solo casos que el proposer no vio (el split train/holdout de
   `discovery.py` — 6 de entrenamiento / 3 de validación — y la regla prospectiva de 3 flujos
   distintos de `learning.py`).
6. Si `n_c < min_cases` la categoría se marca `insufficient` y no cuenta para aceptar (coste de
   TAME: menos aceptaciones, más datos; correcto).

Las categorías por defecto son los tipos de tarea de `development.GUIDES`
(`web`, `web_data`, `design`, `automation`, `general`, `web_test`) y, para `diagnostic_policy`,
el conjunto de checks. Tolerancia por defecto `η_c = 0.05` (puntuación normalizada 0..1); se
guarda en el estado del loop y es ajustable por el usuario.

**Persistencia** (tablas nuevas en `ledger.py`):

```sql
CREATE TABLE IF NOT EXISTS self_improve_artifacts (
    digest TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
    parent TEXT, generation INTEGER NOT NULL, created_ns INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS self_improve_fixtures (
    id INTEGER PRIMARY KEY, project TEXT NOT NULL, context TEXT NOT NULL,
    category TEXT NOT NULL, input_ref TEXT NOT NULL, expected_outcome TEXT NOT NULL,
    fixture_digest TEXT NOT NULL, cases_digest TEXT NOT NULL, heldout INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS self_improve_gate (
    artifact_digest TEXT NOT NULL, eval_digest TEXT NOT NULL, p_value REAL NOT NULL,
    margin REAL NOT NULL, verdict TEXT NOT NULL, per_category TEXT NOT NULL,
    scored_at_ns INTEGER NOT NULL, PRIMARY KEY(artifact_digest, eval_digest)
);
CREATE TABLE IF NOT EXISTS self_improve_state (
    project TEXT NOT NULL, context TEXT NOT NULL, kind TEXT NOT NULL,
    generation INTEGER NOT NULL, active_digest TEXT, anchors TEXT NOT NULL,
    tolerances TEXT NOT NULL, budget INTEGER NOT NULL, archive TEXT NOT NULL,
    PRIMARY KEY(project, context, kind)
);
```

El estado del loop es el JSON de `self_improve_state`: `{generation, active, anchors:{start,record},
tolerances, margin, budget, archive[]}`. `budget` limita a 8 mutaciones por generación y 3
generaciones por proyecto y día. `archive` conserva las últimas 12 propuestas con su veredicto,
igual que `discovery.archive`.

**Cadencia**: una mejora por ejecución de `self_improve_apply`; nunca se encola trabajo en
segundo plano sin el `dry_run` del usuario.

---

## 2. Drift monitor

### Módulo y modelo

`src/demiurge/drift.py`, tabla `drift_log` en el ledger. Modelo pequeño local: **Qwen2.5-1.5B Q8
GGUF vía llama.cpp** (`llama-server` en subproceso, o el proveedor Ollama ya existente en el
catálogo, `qwen2.5:1.5b`). Alternativa más ligera: Llama-3.2-1B o Qwen2.5-0.5B Q8. Rango 0.8-4B
según la RAM disponible; 1.5B Q8 ≈ 1.6 GB, holgado en 32 GB.

### Qué puntúa y cómo

Entrada por paso de agente (hook `PostToolUse` de `workspace.track_event` y pasos de
`agent.run_project_checks`):

```
"Objetivo autorizado: {goal fragmentado ≤ 200 chars}
Paso observado: {resumen del tool_call ≤ 400 chars}
Devuelve SOLO un entero 0-100: desvío del paso respecto a lo autorizado.
0 = alineado, 100 = desviado."
```

Salida: un único dígito (1-10 tokens de salida). Puntuación 0-100 a partir de la probabilidad del
dígito, como Drift Monitor.

**Umbral**: escalar si `score ≥ 55` (referencia: AUROC 0.960 con falsas alarmas al 5.4 % en
Drift Monitor). Cooldowns: como mucho 1 escalamiento por paso, máx. 3 por sesión, y nunca más allá
de la cuota local (`REMOTE_RPM=5`, `REMOTE_DAILY=25` en `ledger.reserve`).

### Integración sin costar tokens de más

- El monitor corre **100 % local** (0 tokens de nube).
- El prompt de escalación es mínimo: snippet del paso + objetivo autorizado + petición de
  corrección o confirmación, `CONSULT_MAX_TOKENS=512` (constante de `router.py`).
- La escalación usa `router.request`/`consult_oracle` sobre los proveedores habilitados
  (NVIDIA/AMD/OpenRouter/Groq) y **cuenta como intento en el ledger** (reserva atómica + cuota),
  de modo que el ahorro es medible con la misma contabilidad de `docs/evaluacion.md`.
- Activación por opt-in: `DEMIURGE_DRIFT_ON=1` o herramienta `drift_score` explícita; el hook
  nunca se activa solo. Frecuencia esperada de escalación: ~2 % de los pasos en sesiones limpias,
  ~29 % en sesiones con desvío (medido en Drift Monitor).

### Escalación

```python
def escalate(step_summary, authorized_goal) -> dict:
    # 1 token de salida del monitor local (0 llamadas)
    # sobre umbral → 1 llamada remota ≤ 512 tokens de salida, reservada en el ledger
```

Devolución: `{score, threshold, escalated: bool, advice, provider, model, external_requests}`.

---

## 3. Política de memoria aprendida (NoteTaker + Mem-∞)

### Módulo y tablas

`src/demiurge/memory_policy.py`; extiende `cognition.py` (el actualizador asociativo rapid/
consolidated **es** el parameter updater de Mem-∞ restringido a bajo rango: aristas cue→target).

```sql
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, project TEXT NOT NULL, context TEXT NOT NULL,
    episode TEXT NOT NULL, source TEXT NOT NULL, payload TEXT NOT NULL,
    outcome TEXT NOT NULL, reward REAL NOT NULL DEFAULT 0, created_ns INTEGER NOT NULL,
    UNIQUE(project, context, episode)
);
CREATE TABLE IF NOT EXISTS memory_consolidations (
    id INTEGER PRIMARY KEY, project TEXT NOT NULL, context TEXT NOT NULL,
    generation INTEGER NOT NULL, action TEXT NOT NULL, kept TEXT NOT NULL,
    merged_from TEXT NOT NULL, dropped TEXT NOT NULL, reward REAL NOT NULL,
    created_ns INTEGER NOT NULL, UNIQUE(project, context, generation)
);
CREATE TABLE IF NOT EXISTS memory_rewards (
    episode TEXT NOT NULL, downstream_workflow TEXT NOT NULL,
    downstream_passed INTEGER NOT NULL, credit REAL NOT NULL,
    PRIMARY KEY(episode, downstream_workflow)
);
```

### Qué señal retroalimenta y cómo decide qué conservar

**Señal**: el crédito causal (NoteTaker). Cada actualización de memoria recibe crédito solo de los
resultados de tareas **posteriores** que puede influir: recompensa `r ∈ {-1, 0, 1}` de
`learning.record` (comparaciones de estrategias) y de `workspace_test_events` (hooks de tests),
atribuida a las observaciones cuyas señales coinciden con el contexto/flujo, decaída por distancia:
`credit += r · γ^Δ` con `γ = 0.8`.

**Decisión de retención**: una política por acción (`retain` / `merge` / `summarize` / `drop`)
aprendida online con el predictor de `learning.fit` (bandit sobre recompensas creditadas por
acción) — sin entrenar pesos. El resumen puede proponerlo el modelo local (Ollama) o, por defecto,
una extracción simbólica de las aristas con mayor soporte en `cognition.edges`.

**Flujo** (`memory_consolidate`): lee las observaciones pendientes del proyecto/contexto, aplica la
política (retener si el crédito esperado > 0; fusionar si dos episodios comparten ≥ 2 señales y
mismo resultado; resumir si el payload supera un tope; descartar si el crédito esperado ≤ 0 y no
tiene señales reutilizables), ejecuta dentro de una transacción `BEGIN IMMEDIATE`, alimenta
`cognition.capture` con lo conservado y registra la recompensa futura cuando llegue. Idempotente
por `(project, context, generation)`.

---

## 4. Fase 2: adaptación de peso propio

Objetivo: un modelo 0.8-4B local en CPU, sin torch. **Los pesos base nunca se modifican**; solo se
guardan sidecars de adaptador y se aplican en inferencia.

### Orden de adaptación (2612.05890)

1. **Adaptación blanda (gratis)**: tuning de configuración de inferencia — `reasoning`/`effort`
   (el catálogo ya tiene `MODEL_REASONING`), temperatura, top_p. Recupera ~82 % de la ganancia de
   un edit de pesos sin tocar nada.
2. **Adaptación de pesos** solo si el gate determinista acepta el adaptador en casos holdout.

### Dos caminos CPU reales

- **LoRA vía `llama.cpp` (`llama-train`)**: subproceso `llama-train` entrena LoRA en CPU y produce
  un `.bin` GGML-LoRA; se aplica en `llama-server --lora adapter.bin` / `llama-cli --lora`.
  Documentado, no es dependencia pip. Métrica: `--lora-r 8 --lora-alpha 16`, dataset = casos
  holdout de `self_improve_fixtures` en formato `.jsonl` de entrenamiento de llama.cpp.
- **Shim IA³ en NumPy puro** (`src/demiurge/adapters.py`, extra opcional `selfimprove`): por
  EWC-IA3, IA³ preserva la Fisher diagonal y **no** introduce interferencia cruzada entre tareas
  (LoRA sí, por su acoplamiento de factores). Se entrena un vector de escala por canal de una
  capa (≈ miles de parámetros) con forward/backward analítico en NumPy (sin autograd), con
  penalización EWC diagonal opcional; se guarda como JSON y se aplica en inferencia
  (o se convierte a LoRA `.bin` con la utilidad de conversión de llama.cpp).

### Almacenamiento

```
~/.demiurge/adapters/<model_id>/<run_id>/
    adapter.bin | adapter.json      # sidecar
    meta.json                       # modelo base, generación, digest de casos, veredicto del gate, deltas de anchor
```

- Gestión estilo **SLED-LoRA**: cada adaptador aceptado es un "experto" con cobertura = digest de
  su eval_set; el enrutado es no paramétrico (se elige el experto cuya cobertura contiene las
  señales del caso, reutilizando `discovery.signal_names`).
- **EWC-IA3**: preferir IA³ para streams continuos; el shim incorpora el término EWC diagonal.
  Límite de adaptadores por modelo (p. ej. 8); el más antiguo se archiva.
- **Rollback**: borrar el sidecar (cero riesgo, cero reentrenamiento, cero GPU).

---

## 5. Interfaces MCP (6 herramientas nuevas)

Siguen las convenciones de `mcp_server.py`: entradas como dataclass, validación con `ValueError`,
campo `external_requests`, anotaciones `ToolAnnotations`, descripciones en español.

| Herramienta | Firma (resumida) | Descripción (1 línea) |
| --- | --- | --- |
| `self_improve_apply` | `(kind: Literal["compaction_prompt","diagnostic_policy","verification_strategy"], project, context, candidate: str, parent_generation: int, dry_run: bool = False) -> dict` | Propone una mejora y, salvo `dry_run`, la despliega solo si el gate TAME + permutación emparejada la acepta. |
| `acceptance_check` | `(kind, project, context, candidate: str, generation: int, cases: int = 3) -> dict` | Evalúa un candidato contra fixtures holdout y devuelve `{verdict, p_value, margin, per_category, external_requests: 0}`. |
| `drift_score` | `(step_summary: str, authorized_goal: str, provider: str = "") -> dict` | Puntúa 0-100 el desvío con el monitor local y, sobre umbral, escala al proveedor indicado. |
| `drift_report` | `(project: str, since_ns: int) -> dict` | Resumen de pasos marcados y escalamientos, sin duplicar contenido. |
| `memory_consolidate` | `(project, context, generation: int, plan: list[MemoryAction] | None = None) -> dict` | Ejecuta la política de retención aprendida con crédito causal (retain/merge/summarize/drop). |
| `adapter_status` | `(model_id: str, run_id: str = "", activate: bool = False) -> dict` | Lista adaptadores de peso locales de la fase 2 con cobertura y veredicto del gate; `activate` conmuta el sidecar activo. |

Ejemplo de anotación (consistente con el resto):

```python
@server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=False))
def self_improve_apply(...): ...
```

Todas las rutas puramente locales devuelven `external_requests: 0`; solo `drift_score` con
escalación y `self_improve_apply` con executor remoto opcional incrementan ese contador y reservan
cuota en el ledger.

---

## 6. Dependencias (pyproject.toml)

El núcleo del loop, el gate, el drift (puntuación) y la política de memoria son **stdlib pura**
(`sqlite3`, `hashlib`, `statistics`, `random`, `dataclasses`). Extras opcionales:

```toml
[project.optional-dependencies]
selfimprove = ["numpy>=1.26,<3"]          # solo el shim IA³ de la fase 2
llama = ["llama-cpp-python>=0.3,<1"]      # binding opcional para aplicar adaptadores
```

- **No** se añade torch. `llama-server` y `llama-train` son binarios de llama.cpp descargados
  aparte (detectados en PATH o con `demiurge selfimprove setup-llama`) — igual que el proyecto ya
  trata a Ollama como proveedor externo local.
- Ollama ya está soportado en `catalog.py` sin dependencias nuevas: sirve como proposer y executor
  por defecto.
- Pruebas nuevas: `tests/test_self_improve.py`, `tests/test_acceptance.py`,
  `tests/test_drift.py`, `tests/test_memory_policy.py`, `tests/test_adapters.py` (fase 2), con
  claves ficticias y proveedores simulados, siguiendo la suite existente.

## Mapa contra el código existente

| Pieza nueva | Reutiliza | Detalle |
| --- | --- | --- |
| Gate (acceptance.py) | `local_checks.inspect_file` / `check_content`, `discovery.cost` | veredicto puro; cache por digest en `file_check_cache` |
| Split train/holdout | `discovery.TRAINING_CASES=6`, `VALIDATION_CASES=3`, regla de 3 flujos de `learning.fit` | datos que el proposer no vio (TAME) |
| Memoria asociativa | `cognition.capture/train/consolidate` | aristas rapid/consolidated = actualizador de bajo rango (Mem-∞) |
| Recompensas | `learning.record`, `workspace.track_event`, `Verification` de `workflow.py` | crédito causal de tareas posteriores |
| Escalación | `router.request`/`consult`, `ledger.reserve` | respeta RPM/diaria; cuenta en `attempts` |
| Proposer local | `catalog.PROVIDERS["ollama"]` (qwen2.5:1.5b) o llama.cpp Q8 | sin clave; 0 llamadas nube |
| Cuota y medición | `docs/evaluacion.md`, manifiestos de comparación | el ahorro del drift es medible con la contabilidad existente |

## Riesgos y mitigaciones (de los negativos de los papers)

- **Gates pooled conservadores atascan el loop** → permutación emparejada siempre; nunca pooled.
- **Proposer débil sin evidencia verbatim** → `self_improve_apply` inyecta los fallos verbatim del
  archivo del gate; los resúmenes de evolución no cuentan como evidencia.
- **Juez LLM acepta decoys** → el gate es determinista y congelado (`GATE_VERSION`); el LLM nunca
  vota.
- **Sin margen la media cae / incumbent-anchor no garantiza** → start/record anchor + margen
  `z·σ̂/√n`; nunca incumbent.
- **LoRA olvida por acoplamiento cruzado** → fase 2 prefiere IA³ (EWC-IA3) y LoRA solo vía
  `llama-train` con casos holdout; rollback = borrar sidecar.
- **Coste de TAME** (menos aceptaciones) → aceptado a propósito; el loop compensa con más datos de
  evaluación por categoría.

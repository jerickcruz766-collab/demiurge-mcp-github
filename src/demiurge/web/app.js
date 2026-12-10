const byId = (id) => document.getElementById(id);
const connection = byId("connection");
const chat = byId("chat");
const key = byId("key");
const model = byId("model");
const send = byId("send");
const status = byId("status") ?? byId("setup-status");
const practice = byId("practice");
const setupCards = byId("setup-cards");
const setupControls = [byId("show-config"), byId("run-exercise")].filter(Boolean);
const forms = [...document.querySelectorAll(".provider-form")];
const pendingForms = new Set();
const names = Object.fromEntries(forms.map((form) => [
  form.dataset.provider, form.closest("article").querySelector("h3").textContent,
]));
const keyPrefixes = { "gsk_": "groq", "sk-or-v1-": "openrouter", "nvapi-": "nvidia" };
let authorization = "";
let historyMessages = [];
let activityTimer = 0;
let activityLoading = false;
let activityPayload = "";
const playedSignals = new Set();

async function api(path, body) {
  const headers = {};
  if (authorization) headers.Authorization = "Bearer " + authorization;
  const options = body === undefined ? { headers } : {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  options.credentials = "same-origin";
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    const error = new Error(
      "El panel local se detuvo por inactividad. Vuelve a abrirlo desde Demiurge o pide al asistente «Abre la configuración de Demiurge».",
    );
    error.offline = true;
    throw error;
  }
  let data;
  try {
    data = await response.json();
  } catch {
    const error = new Error(
      "El panel local no respondió con datos válidos. Vuelve a abrirlo desde Demiurge.",
    );
    error.offline = !response.ok;
    throw error;
  }
  const route = JSON.parse(response.headers.get("X-Demiurge-Route") || "[]");
  if (!response.ok) {
    const error = new Error(data.error?.message || "No se pudo completar la solicitud.");
    error.route = route;
    error.status = response.status;
    throw error;
  }
  return { data, route, provider: response.headers.get("X-Demiurge-Provider") };
}

function renderRoute(element, steps, labels) {
  const reasons = {
    reported_quota: "Avisó que ya no tenía cuota. Se omitió antes de enviar.",
    provider_pause: "Seguía en pausa tras una respuesta anterior del proveedor. Se omitió.",
    local_quota: "Llegó al límite de esta instalación. Se omitió.",
    missing_key: "Falta una clave activa. Se omitió.",
    connection_error: "La conexión se interrumpió. El servicio puede haber contado el intento.",
    provider_timeout: "Se agotó el tiempo de espera. El servicio puede haber contado el intento.",
  };
  const descriptions = {
    401: "El proveedor rechazó la clave.",
    402: "El proveedor señaló que faltaba saldo.",
    429: "El proveedor rechazó la consulta por un límite de uso.",
  };
  element.replaceChildren(...steps.map((step) => {
    const item = document.createElement("li");
    const name = labels[step.provider] ?? step.provider;
    const description = step.decision === "answered" ? "Respondió."
      : reasons[step.reason] ?? descriptions[step.status] ?? `La consulta falló (HTTP ${step.status}).`;
    item.textContent = `${name} · ${description}`;
    return item;
  }));
}

function showRoute(steps) {
  const details = byId("route-details");
  details.hidden = !steps.length;
  details.open = steps.length > 1;
  renderRoute(byId("route-steps"), steps, names);
}

function updateProvider(form, message, state) {
  const notice = form.querySelector(".provider-status:not([data-model-status])");
  notice.textContent = message;
  notice.dataset.state = state;
}

const reasoningLabels = { on: "Activado", off: "Desactivado", low: "Bajo", medium: "Intermedio", high: "Alto", max: "Máximo" };

function modelOption(id, options = []) {
  const option = new Option(id, id);
  option.dataset.reasoning = options.join(",");
  return option;
}

function renderReasoning(form, selected = "") {
  const model = form.elements.namedItem("model");
  const reasoning = form.elements.namedItem("reasoning");
  const choices = model.selectedOptions[0]?.dataset.reasoning?.split(",").filter(Boolean) ?? [];
  const label = form.querySelector("[data-reasoning-label]");
  label.textContent = choices.includes("on") ? "Pensamiento" : "Razonamiento";
  label.parentElement.hidden = choices.length === 0;
  reasoning.replaceChildren(new Option("Valor del proveedor", ""), ...choices.map((id) => new Option(reasoningLabels[id], id)));
  reasoning.value = choices.includes(selected) ? selected : "";
}

function renderModelProfile(form, profile) {
  const editor = form.querySelector("[data-model-actions]");
  if (!editor) return;
  const picker = form.elements.namedItem("model");
  editor.hidden = !profile;
  if (!profile) {
    delete form.dataset.savedModel;
    delete form.dataset.savedReasoning;
    return;
  }
  const option = [...picker.options].find((item) => item.value === profile.model);
  if (option) option.dataset.reasoning = profile.reasoning_options.join(",");
  else picker.add(modelOption(profile.model, profile.reasoning_options));
  editor.querySelector("[data-saved-model]").textContent = `Modelo guardado · ${profile.model}`;
  if (form.dataset.savedModel !== profile.model || form.dataset.savedReasoning !== profile.reasoning) {
    picker.value = profile.model;
    form.dataset.savedModel = profile.model;
    form.dataset.savedReasoning = profile.reasoning;
    renderReasoning(form, profile.reasoning);
    if (setupCards) picker.closest(".model-options").open = true;
  }
}

function bindKeyHint(form, input) {
  const notice = form.querySelector(".key-hint");
  const move = form.querySelector("[data-move-key]");

  function destination() {
    const value = input.value.trim();
    const prefix = Object.keys(keyPrefixes).find((item) => value.startsWith(item));
    const provider = keyPrefixes[prefix];
    return forms.find((candidate) => candidate !== form && candidate.dataset.provider === provider);
  }

  function updateHint() {
    const target = destination();
    const name = target ? names[target.dataset.provider] : "";
    notice.textContent = name ? `El inicio de esta clave coincide con el formato de ${name}.` : "";
    move.hidden = !target;
    move.textContent = name ? `Mover a ${name}` : "";
  }

  input.addEventListener("input", updateHint);
  move.addEventListener("click", () => {
    const target = destination();
    if (!target) return;
    const targetInput = target.elements.namedItem("key");
    if (targetInput.value.trim()) {
      notice.textContent = `La ficha de ${names[target.dataset.provider]} ya contiene una clave. Revísala antes de mover esta.`;
      return;
    }
    targetInput.value = input.value.trim();
    input.value = "";
    updateHint();
    target.closest("details").open = true;
    targetInput.dispatchEvent(new Event("input"));
    targetInput.focus();
  });
  return updateHint;
}

function updateModels(listing) {
  const selected = model.value;
  model.replaceChildren();
  for (const item of listing.data) {
    const id = item.id.split("/")[1];
    if (id === "code" || id === "reasoning") continue;
    const label = { auto: "Automático", council: "Dos opiniones en paralelo",
                    review: "Revisar con otro modelo" }[id] ?? names[id] ?? id;
    model.add(new Option(label, item.id));
  }
  if ([...model.options].some((option) => option.value === selected)) model.value = selected;
  model.disabled = !model.options.length;
  send.disabled = model.disabled;
  status.textContent = model.disabled ? "Conecta un proveedor en su ficha para empezar." : "";
}

async function refresh() {
  const [setupResult, models] = await Promise.all([api("/setup/status"), model ? api("/v1/models") : null]);
  if (models) updateModels(models.data);
  const setup = setupResult.data;
  const countValue = document.querySelector("[data-setup-count]");
  if (countValue) {
    const total = setup.profiles.length;
    countValue.textContent = String(total);
    const countLabel = document.querySelector("[data-setup-count-label]");
    if (countLabel) countLabel.textContent = total === 1 ? "proveedor conectado" : "proveedores conectados";
    const namesList = document.querySelector("[data-setup-names]");
    if (namesList) {
      namesList.textContent = total
        ? setup.profiles.map((entry) => entry.name ?? names[entry.provider] ?? entry.provider).join(" · ")
        : "Sin conexiones todavía.";
    }
  }
  for (const form of forms) {
    const id = form.dataset.provider;
    const profile = setup.profiles.find((item) => item.provider === id);
    const pause = setup.paused.find((item) => item.provider === id);
    const usage = setup.usage.find((item) => item.provider === id);
    const button = form.querySelector('button[type="submit"]');
    const backup = form.querySelector("[data-save-backup]");
    renderModelProfile(form, profile);
    button.disabled = pendingForms.has(form);
    form.querySelector("[data-disconnect]").hidden = !profile;
    if (backup) {
      backup.hidden = !profile;
      backup.disabled = pendingForms.has(form);
    }
    if (profile) {
      form.closest("details").open = true;
      const label = id === "amd"
        ? (profile.delegate ? "Conectado y habilitado como respaldo" : "Conectado para uso directo")
        : "Conectado";
      const current = pause?.source === "provider_response" ? "El proveedor reportó cero solicitudes restantes"
        : pause ? "En pausa temporal" : label;
      updateProvider(form, usage ? `${current} · ${usage.attempts} intentos hoy` : current, "active");
      if (form.elements.automatic) form.elements.automatic.checked = profile.delegate;
    } else {
      updateProvider(form, "", "");
    }
  }
  if (setupCards) {
    const connected = setup.profiles
      .map((entry) => entry.name ?? names[entry.provider] ?? entry.provider)
      .join(", ");
    status.textContent = setup.profiles.length
      ? `Conectado: ${connected}. Puedes añadir otra clave en cualquier proveedor.`
      : "Elige una ficha y pega tu clave para conectar tu primer proveedor.";
  }
}

function activityNumber(value) {
  return new Intl.NumberFormat("es-ES").format(Number(value) || 0);
}

function setMetric(name, value) {
  const node = document.querySelector(`[data-metric="${name}"]`);
  if (node) node.textContent = value;
}

function shortProvider(name) {
  return name.length > 10 ? `${name.slice(0, 9)}…` : name;
}

function signalTime(value) {
  const diff = Date.now() - Date.parse(value);
  if (!Number.isFinite(diff)) return "";
  const minutes = Math.round(diff / 60000);
  if (minutes < 1) return "ahora";
  if (minutes < 60) return `hace ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `hace ${hours} h`;
  return `hace ${Math.round(hours / 24)} d`;
}

const globeColors = ["#e18bff", "#a8aafb", "#6fc9f7"];
const globeReduce = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
let globeData = null;
let globeStarted = false;
let globeSignals = [];
const globeRotation = { y: 0.7, x: -0.18 };
let globeDragging = false;
let globePointer = null;
let globeLastInput = 0;
let globeFrame = 0;
let globeLastTime = 0;
let globeContext = null;
let globeMesh = null;
let globe3D = null;
let globePointerPos = null;
let globeBulgeDir = [0, 0, -1];
let globeBulgeTarget = 0;
let globeBulge = 0;

const orbVertexShader = `
precision highp float;
attribute vec3 aPosition;
uniform vec2 uRotation;
uniform vec3 uBulge;
uniform float uBulgeStrength;
uniform float uTime;
varying vec3 vNormal;
varying vec3 vCamera;
varying vec3 vObject;
varying float vDeform;

float hash(vec3 p) {
  p = fract(p * 0.3183099 + 0.1);
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float noise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hash(i), hash(i + vec3(1.0, 0.0, 0.0)), f.x),
        mix(hash(i + vec3(0.0, 1.0, 0.0)), hash(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
    mix(mix(hash(i + vec3(0.0, 0.0, 1.0)), hash(i + vec3(1.0, 0.0, 1.0)), f.x),
        mix(hash(i + vec3(0.0, 1.0, 1.0)), hash(i + vec3(1.0, 1.0, 1.0)), f.x), f.y), f.z);
}

float fbm(vec3 p) {
  float value = 0.0;
  float amplitude = 0.5;
  for (int index = 0; index < 3; index += 1) {
    value += amplitude * noise(p);
    p *= 2.03;
    amplitude *= 0.5;
  }
  return value;
}

void main() {
  vec3 p = normalize(aPosition);
  float n = fbm(p * 2.6 + vec3(0.0, uTime * 0.06, 0.0));
  float bulge = uBulgeStrength * pow(max(dot(p, uBulge), 0.0), 8.0);
  float radius = 1.0 + 0.07 * (n - 0.5) * 2.0 + 0.2 * bulge;
  vec3 pos = p * radius;
  float cy = cos(uRotation.x);
  float sy = sin(uRotation.x);
  vec3 q = vec3(pos.x * cy - pos.z * sy, pos.y, pos.x * sy + pos.z * cy);
  float cx = cos(uRotation.y);
  float sx = sin(uRotation.y);
  q = vec3(q.x, q.y * cx - q.z * sx, q.y * sx + q.z * cx);
  float scale = 900.0 / (900.0 + q.z * 240.0);
  vec2 screen = vec2(360.0 + q.x * 240.0 * scale, 360.0 + q.y * 240.0 * scale);
  gl_Position = vec4(screen.x / 360.0 - 1.0, 1.0 - screen.y / 360.0, q.z * 0.5, 1.0);
  vNormal = normalize(q);
  vCamera = q;
  vObject = p;
  vDeform = bulge;
}
`;

const orbFragmentShader = `
precision highp float;
varying vec3 vNormal;
varying vec3 vCamera;
varying vec3 vObject;
varying float vDeform;
uniform float uTime;
uniform float uPulse;

float hash(vec3 p) {
  p = fract(p * 0.3183099 + 0.1);
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float noise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hash(i), hash(i + vec3(1.0, 0.0, 0.0)), f.x),
        mix(hash(i + vec3(0.0, 1.0, 0.0)), hash(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
    mix(mix(hash(i + vec3(0.0, 0.0, 1.0)), hash(i + vec3(1.0, 0.0, 1.0)), f.x),
        mix(hash(i + vec3(0.0, 1.0, 1.0)), hash(i + vec3(1.0, 1.0, 1.0)), f.x), f.y), f.z);
}

float band(float x, float width) {
  float d = abs(fract(x + 0.5) - 0.5);
  return 1.0 - smoothstep(width, width * 1.9, d);
}

vec3 hash3(vec3 p) {
  p = vec3(dot(p, vec3(127.1, 311.7, 74.7)),
           dot(p, vec3(269.5, 183.3, 246.1)),
           dot(p, vec3(113.5, 271.9, 124.6)));
  return fract(sin(p) * 43758.5453);
}

float cellEdge(vec3 p) {
  vec3 cell = floor(p);
  vec3 local = fract(p);
  float first = 8.0;
  float second = 8.0;
  for (int x = -1; x <= 1; x += 1) {
    for (int y = -1; y <= 1; y += 1) {
      for (int z = -1; z <= 1; z += 1) {
        vec3 offset = vec3(float(x), float(y), float(z));
        vec3 point = hash3(cell + offset);
        float d = length(offset + point - local);
        if (d < first) { second = first; first = d; }
        else if (d < second) { second = d; }
      }
    }
  }
  return second - first;
}

void main() {
  vec3 normal = normalize(vNormal);
  vec3 view = normalize(vec3(0.0, 0.0, -3.75) - vCamera);
  float facing = clamp(dot(normal, view), 0.0, 1.0);
  float fresnel = pow(1.0 - facing, 2.4);

  float lat = asin(clamp(vObject.y, -1.0, 1.0));
  float lon = atan(vObject.z, vObject.x);
  float warp = noise(vObject * 3.4 + vec3(0.7, 1.3, 2.1)) - 0.5;
  float latLines = lat + warp * 0.42;
  float lonLines = lon + warp * 0.8;
  float gateA = smoothstep(0.28, 0.52, noise(vObject * 5.5 + 3.0));
  float gateB = smoothstep(0.34, 0.58, noise(vObject * 8.5 + 7.0));
  float rings = band(latLines * 3.0 / 3.1415926 + 0.5, 0.03);
  float meridians = band(lonLines * 8.0 / 6.2831853, 0.026);
  float diagonals = band((latLines * 5.0 + lonLines * 3.0) / 3.1415926, 0.018);
  float circuits = max(rings * gateA, max(meridians * gateB, diagonals * gateA * gateB));
  circuits += 0.35 * band(latLines * 9.0 / 3.1415926 + 0.5, 0.012) * gateB;
  float cells = 1.0 - smoothstep(0.006, 0.035, cellEdge(vObject * 3.1));
  circuits = max(circuits * 0.65, cells * 0.8);

  float pulse = 0.78 + 0.22 * sin(uTime * 1.7 + lat * 9.0 + lon * 4.0);
  vec3 violet = vec3(0.88, 0.55, 1.0);
  vec3 sky = vec3(0.44, 0.79, 0.97);
  float tone = clamp(latLines / 1.6 + 0.5, 0.0, 1.0);
  vec3 circuitColor = mix(violet, sky, tone);
  vec3 base = mix(vec3(0.008, 0.011, 0.032), vec3(0.05, 0.026, 0.10), facing);
  float core = pow(facing, 4.0) * (0.09 + 0.05 * uPulse);
  vec3 halfVector = normalize(view + normalize(vec3(-0.35, -0.55, -0.8)));
  float specular = pow(max(dot(normal, halfVector), 0.0), 64.0) * (0.3 + 0.5 * vDeform);
  vec3 color = base;
  color += circuitColor * circuits * (0.8 + 0.5 * pulse);
  color += violet * core;
  color += vec3(0.66, 0.74, 1.0) * fresnel * 0.5;
  color += vec3(0.92, 0.88, 1.0) * specular;
  color += (hash(vec3(gl_FragCoord.xy, 1.0)) - 0.5) / 255.0;
  gl_FragColor = vec4(color, 1.0);
}
`;

function compileOrbShader(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const message = gl.getShaderInfoLog(shader) || "No se pudo compilar el shader del orbe.";
    gl.deleteShader(shader);
    throw new Error(message);
  }
  return shader;
}

function buildOrbGeometry(segments = 96, rings = 48) {
  const positions = [];
  const indices = [];
  for (let y = 0; y <= rings; y += 1) {
    const phi = (y / rings) * Math.PI;
    for (let x = 0; x <= segments; x += 1) {
      const theta = (x / segments) * Math.PI * 2;
      positions.push(
        Math.sin(phi) * Math.cos(theta),
        Math.cos(phi),
        Math.sin(phi) * Math.sin(theta),
      );
    }
  }
  for (let y = 0; y < rings; y += 1) {
    for (let x = 0; x < segments; x += 1) {
      const a = y * (segments + 1) + x;
      const b = a + segments + 1;
      indices.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }
  return { positions: new Float32Array(positions), indices: new Uint16Array(indices) };
}

function createOrb3D(canvas) {
  if (!canvas) return null;
  let gl = null;
  try {
    gl = canvas.getContext("webgl", {
      alpha: true,
      antialias: true,
      premultipliedAlpha: true,
      powerPreference: "high-performance",
    });
  } catch {
    gl = null;
  }
  if (!gl) {
    canvas.hidden = true;
    return null;
  }
  let program = null;
  try {
    const vertex = compileOrbShader(gl, gl.VERTEX_SHADER, orbVertexShader);
    const fragment = compileOrbShader(gl, gl.FRAGMENT_SHADER, orbFragmentShader);
    program = gl.createProgram();
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw new Error(gl.getProgramInfoLog(program) || "No se pudo enlazar el shader del orbe.");
    }
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
  } catch (error) {
    console.warn("Orbe 3D no disponible:", error.message);
    canvas.hidden = true;
    return null;
  }
  const geometry = buildOrbGeometry();
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, geometry.positions, gl.STATIC_DRAW);
  const location = gl.getAttribLocation(program, "aPosition");
  gl.enableVertexAttribArray(location);
  gl.vertexAttribPointer(location, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, geometry.indices, gl.STATIC_DRAW);
  const uniforms = {
    rotation: gl.getUniformLocation(program, "uRotation"),
    bulge: gl.getUniformLocation(program, "uBulge"),
    bulgeStrength: gl.getUniformLocation(program, "uBulgeStrength"),
    time: gl.getUniformLocation(program, "uTime"),
    pulse: gl.getUniformLocation(program, "uPulse"),
  };
  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LESS);
  gl.disable(gl.CULL_FACE);
  gl.clearColor(0, 0, 0, 0);
  const dpr = Math.min(1.35, window.devicePixelRatio || 1);
  canvas.width = 720 * dpr;
  canvas.height = 720 * dpr;
  gl.viewport(0, 0, canvas.width, canvas.height);
  canvas.hidden = false;
  canvas.parentElement?.classList.add("is-3d");
  canvas.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    globe3D = null;
    canvas.hidden = true;
    canvas.parentElement?.classList.remove("is-3d");
    drawGlobe(performance.now());
  });
  return {
    draw(now) {
      const reduce = globeReduce();
      const pulse = reduce ? 0.5 : 0.5 + 0.5 * Math.sin(now * 0.0011);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.useProgram(program);
      gl.uniform2f(uniforms.rotation, globeRotation.y, globeRotation.x);
      gl.uniform3f(uniforms.bulge, globeBulgeDir[0], globeBulgeDir[1], globeBulgeDir[2]);
      gl.uniform1f(uniforms.bulgeStrength, globeBulge);
      gl.uniform1f(uniforms.time, reduce ? 0 : (now * 0.001) % 1000);
      gl.uniform1f(uniforms.pulse, pulse);
      gl.drawElements(gl.TRIANGLES, geometry.indices.length, gl.UNSIGNED_SHORT, 0);
    },
  };
}

function updateGlobeBulge(canvas) {
  if (!globe3D || !globePointerPos) return;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const px = ((globePointerPos.x - rect.left) / rect.width) * 720;
  const py = ((globePointerPos.y - rect.top) / rect.height) * 720;
  const nx = (px - 360) / 240;
  const ny = (py - 360) / 240;
  const distance = nx * nx + ny * ny;
  if (distance >= 1) {
    globeBulgeTarget = 0;
    return;
  }
  const nz = -Math.sqrt(1 - distance);
  const cx = Math.cos(globeRotation.x);
  const sx = Math.sin(globeRotation.x);
  const cy = Math.cos(globeRotation.y);
  const sy = Math.sin(globeRotation.y);
  const y = ny * cx + nz * sx;
  const z = -ny * sx + nz * cx;
  const ox = nx * cy + z * sy;
  const oz = -nx * sy + z * cy;
  const length = Math.hypot(ox, y, oz) || 1;
  globeBulgeDir = [ox / length, y / length, oz / length];
  globeBulgeTarget = 1;
}

function mixGlobeColor(value) {
  const from = [225, 139, 255];
  const to = [111, 201, 247];
  const t = Math.max(0, Math.min(1, value));
  return `rgb(${Math.round(from[0] + (to[0] - from[0]) * t)}, ${Math.round(from[1] + (to[1] - from[1]) * t)}, ${Math.round(from[2] + (to[2] - from[2]) * t)})`;
}

function buildGlobeMesh() {
  const traces = [];
  const nodes = [];
  const deform = (x, y, z) => {
    const noise = 1 + .07 * Math.sin(3 * x + 1.7) * Math.cos(2.5 * y - .6) + .035 * Math.sin(5 * z + 2.1);
    return [x * noise, y * noise, z * noise];
  };
  const surfacePoint = (lat, lon, radius) => {
    const [x, y, z] = deform(
      Math.cos(lat) * Math.cos(lon) * radius,
      Math.sin(lat) * radius,
      Math.cos(lat) * Math.sin(lon) * radius,
    );
    return [x, y, z];
  };
  for (const lat of [-70, -50, -30, -10, 10, 30, 50, 70]) {
    for (let startLon = 0; startLon < 360; startLon += 90) {
      const path = [];
      for (let step = 0; step <= 12; step += 1) {
        const lon = ((startLon + (lat + 70) * .7 + step * 7.5) * Math.PI) / 180;
        path.push(surfacePoint((lat * Math.PI) / 180, lon, 1.008));
      }
      traces.push(path);
    }
  }
  for (let lon = 0; lon < 360; lon += 30) {
    for (let startLat = -75; startLat < 75; startLat += 50) {
      const path = [];
      for (let step = 0; step <= 10; step += 1) {
        const lat = ((startLat + step * 5) * Math.PI) / 180;
        path.push(surfacePoint(lat, (lon * Math.PI) / 180, 1.008));
      }
      traces.push(path);
    }
  }
  for (const lat of [-30, 0, 30]) {
    for (let lon = 0; lon < 360; lon += 30) {
      nodes.push(surfacePoint((lat * Math.PI) / 180, (lon * Math.PI) / 180, 1.012));
    }
  }
  return { traces, nodes };
}

function renderSphere(activity) {
  const canvas = byId("activity-sphere");
  if (!canvas) return;
  globeData = activity;
  const fresh = [];
  for (const attempt of activity.recent) {
    const key = `${attempt.provider}:${attempt.started}`;
    if (!playedSignals.has(key)) {
      playedSignals.add(key);
      fresh.push(attempt);
    }
  }
  if (!globeReduce()) {
    fresh.slice(0, 8).forEach((attempt, index) => {
      if (!activity.providers.some((item) => item.provider === attempt.provider)) return;
      globeSignals.push({
        provider: attempt.provider,
        outcome: attempt.outcome,
        start: performance.now() + index * 120,
      });
    });
    if (globeSignals.length > 16) globeSignals = globeSignals.slice(-16);
  }
  const summary = activity.providers.length
    ? `${activityNumber(activity.totals.attempts)} peticiones en ${activity.days} días: ` +
      activity.providers.map((item) => `${item.name} ${activityNumber(item.attempts)}`).join(", ") + "."
    : `Sin actividad registrada en los últimos ${activity.days} días.`;
  const description = byId("sphere-desc");
  if (description) description.textContent = summary;
  const caption = byId("activity-caption");
  if (caption) caption.textContent = summary;
  startGlobe(canvas);
}

function startGlobe(canvas) {
  if (globeStarted) return;
  globeStarted = true;
  const dpr = Math.min(1.5, window.devicePixelRatio || 1);
  canvas.width = 720 * dpr;
  canvas.height = 720 * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  globeContext = ctx;
  globeMesh = buildGlobeMesh();
  globe3D = createOrb3D(byId("activity-orb"));
  globeLastTime = performance.now();
  canvas.addEventListener("pointerdown", (event) => {
    globeDragging = true;
    globePointer = { x: event.clientX, y: event.clientY };
    globePointerPos = { x: event.clientX, y: event.clientY };
    try { canvas.setPointerCapture(event.pointerId); } catch {}
    globeLastInput = performance.now();
    updateGlobeBulge(canvas);
  });
  canvas.addEventListener("pointermove", (event) => {
    globePointerPos = { x: event.clientX, y: event.clientY };
    if (globeDragging && globePointer) {
      globeRotation.y += (event.clientX - globePointer.x) * 0.007;
      globeRotation.x = Math.max(-1.05, Math.min(1.05, globeRotation.x + (event.clientY - globePointer.y) * 0.005));
      globePointer = { x: event.clientX, y: event.clientY };
      globeLastInput = performance.now();
    }
    updateGlobeBulge(canvas);
  });
  const release = (event) => {
    globeDragging = false;
    globePointer = null;
    globeLastInput = performance.now();
    if (event && event.pointerType !== "mouse") {
      globePointerPos = null;
      globeBulgeTarget = 0;
    }
  };
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("pointerleave", () => {
    globePointerPos = null;
    globeBulgeTarget = 0;
  });
  const frame = (now) => {
    globeFrame = window.requestAnimationFrame(frame);
    if (document.hidden) return;
    const delta = Math.min(0.05, (now - globeLastTime) / 1000 || 0);
    globeLastTime = now;
    if (!globeDragging && !globeReduce() && now - globeLastInput > 2200) {
      globeRotation.y += delta * 0.22;
    }
    if (Math.abs(globeRotation.y) > Math.PI * 4) globeRotation.y %= Math.PI * 2;
    globeBulge += (globeBulgeTarget - globeBulge) * Math.min(1, delta * 9);
    if (globePointerPos) updateGlobeBulge(canvas);
    globe3D?.draw(now);
    drawGlobe(now);
  };
  globeFrame = window.requestAnimationFrame(frame);
}

function projectGlobe(x, y, z) {
  const cy = Math.cos(globeRotation.y);
  const sy = Math.sin(globeRotation.y);
  const rx = x * cy - z * sy;
  let rz = x * sy + z * cy;
  const cx = Math.cos(globeRotation.x);
  const sx = Math.sin(globeRotation.x);
  const ry = y * cx - rz * sx;
  rz = y * sx + rz * cx;
  const radius = 240;
  const focal = 900;
  const scale = focal / (focal + rz * radius);
  return { x: 360 + rx * radius * scale, y: 360 + ry * radius * scale, z: rz, scale };
}

function drawGlobe(now) {
  const ctx = globeContext;
  if (!ctx) return;
  const data = globeData;
  ctx.clearRect(0, 0, 720, 720);
  const reduce = globeReduce();
  const providers = data ? data.providers : [];
  const recent = data ? [...data.recent].reverse() : [];
  const totalAttempts = data ? data.totals.attempts : 0;
  const today = data ? data.today.attempts : 0;
  const layered = Boolean(globe3D);

  if (!layered) {
    const halo = ctx.createRadialGradient(360, 360, 60, 360, 360, 330);
    halo.addColorStop(0, "rgba(197,139,255,.10)");
    halo.addColorStop(.5, "rgba(111,201,247,.04)");
    halo.addColorStop(1, "rgba(7,10,23,0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(360, 360, 330, 0, Math.PI * 2);
    ctx.fill();
  }

  const sphereRadius = 240;
  if (!layered) {
    const base = ctx.createRadialGradient(318, 306, 20, 360, 360, sphereRadius);
    base.addColorStop(0, "#241a3c");
    base.addColorStop(.5, "#130e28");
    base.addColorStop(1, "#070a17");
    ctx.fillStyle = base;
    ctx.beginPath();
    ctx.arc(360, 360, sphereRadius, 0, Math.PI * 2);
    ctx.fill();
    const rim = ctx.createRadialGradient(360, 360, sphereRadius * .82, 360, 360, sphereRadius);
    rim.addColorStop(0, "rgba(197,139,255,0)");
    rim.addColorStop(.82, "rgba(197,139,255,.06)");
    rim.addColorStop(1, "rgba(197,139,255,.32)");
    ctx.fillStyle = rim;
    ctx.beginPath();
    ctx.arc(360, 360, sphereRadius, 0, Math.PI * 2);
    ctx.fill();
    const specular = ctx.createRadialGradient(300, 290, 0, 300, 290, 120);
    specular.addColorStop(0, "rgba(225,205,255,.10)");
    specular.addColorStop(1, "rgba(225,205,255,0)");
    ctx.fillStyle = specular;
    ctx.beginPath();
    ctx.arc(300, 290, 120, 0, Math.PI * 2);
    ctx.fill();

    const mesh = globeMesh || (globeMesh = buildGlobeMesh());
    ctx.save();
    ctx.beginPath();
    ctx.arc(360, 360, sphereRadius, 0, Math.PI * 2);
    ctx.clip();
    for (const trace of mesh.traces) {
      const projectedTrace = trace.map((point) => projectGlobe(point[0], point[1], point[2]));
      const averageZ = projectedTrace.reduce((sum, point) => sum + point.z, 0) / projectedTrace.length;
      if (averageZ >= 0) continue;
      const averageY = trace.reduce((sum, point) => sum + point[1], 0) / trace.length;
      ctx.beginPath();
      projectedTrace.forEach((point, index) => {
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.strokeStyle = "rgba(7,10,23,.82)";
      ctx.lineWidth = 4;
      ctx.stroke();
      ctx.strokeStyle = mixGlobeColor((averageY + 1) / 2);
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }
    ctx.globalCompositeOperation = "lighter";
    for (const node of mesh.nodes) {
      const projected = projectGlobe(node[0], node[1], node[2]);
      if (projected.z >= 0) continue;
      ctx.beginPath();
      ctx.arc(projected.x, projected.y, 1.8, 0, Math.PI * 2);
      ctx.fillStyle = mixGlobeColor((node[1] + 1) / 2);
      ctx.globalAlpha = .75;
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    ctx.restore();
  }

  ctx.save();
  ctx.strokeStyle = "rgba(120,145,220,.25)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.arc(360, 360, 340, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([2, 8]);
  ctx.strokeStyle = "rgba(120,145,220,.16)";
  ctx.beginPath();
  ctx.arc(360, 360, 318, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();

  for (let index = 0; index < 60; index += 1) {
    const attempt = recent[index];
    const angle = ((-90 + index * 6) * Math.PI) / 180;
    const state = attempt ? attempt.outcome : "empty";
    const inner = state === "error" ? 326 : 322;
    ctx.beginPath();
    ctx.moveTo(360 + Math.cos(angle) * inner, 360 + Math.sin(angle) * inner);
    ctx.lineTo(360 + Math.cos(angle) * 336, 360 + Math.sin(angle) * 336);
    ctx.strokeStyle = state === "ok" ? "#b79dff" : state === "error" ? "#ffb86b" : state === "pending" ? "#6fc9f7" : "rgba(236,234,247,.12)";
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  const total = Math.max(totalAttempts, 1);
  const gap = providers.length ? 20 : 0;
  const available = 360 - gap * providers.length;
  let cursor = -90;
  ctx.save();
  ctx.lineWidth = 8;
  ctx.lineCap = "round";
  ctx.strokeStyle = "rgba(236,234,247,.08)";
  ctx.beginPath();
  ctx.arc(360, 360, 300, 0, Math.PI * 2);
  ctx.stroke();
  const arcGradient = ctx.createLinearGradient(100, 100, 620, 620);
  arcGradient.addColorStop(0, "#e18bff");
  arcGradient.addColorStop(1, "#6fc9f7");
  providers.forEach((item) => {
    const arcAngle = available * (item.attempts / total);
    const start = cursor + gap / 2;
    const end = start + arcAngle;
    ctx.beginPath();
    ctx.arc(360, 360, 300, (start * Math.PI) / 180, (end * Math.PI) / 180);
    ctx.strokeStyle = arcGradient;
    ctx.globalAlpha = .9;
    ctx.stroke();
    cursor += arcAngle + gap;
  });
  ctx.restore();

  if (!reduce) {
    const sweep = ((now % 9000) / 9000) * Math.PI * 2;
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(360, 360);
    ctx.arc(360, 360, 340, sweep - 0.32, sweep);
    ctx.closePath();
    ctx.fillStyle = "rgba(160,150,255,.045)";
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(360, 360);
    ctx.lineTo(360 + Math.cos(sweep) * 340, 360 + Math.sin(sweep) * 340);
    ctx.strokeStyle = "rgba(180,200,255,.22)";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();
  }

  const maxAttempts = Math.max(...providers.map((item) => item.attempts), 1);
  const nodes = providers.map((item, index) => {
    const lon = (index / Math.max(providers.length, 1)) * Math.PI * 2;
    const lat = 0.18;
    const point = [Math.cos(lat) * Math.cos(lon), Math.sin(lat), Math.cos(lat) * Math.sin(lon)];
    return { item, projected: projectGlobe(point[0], point[1], point[2]), color: globeColors[index % globeColors.length] };
  });
  nodes.sort((a, b) => b.projected.z - a.projected.z);
  for (const node of nodes) {
    const { projected, item, color } = node;
    const front = projected.z < 0;
    if (!front) continue;
    const radius = (4 + Math.sqrt(item.attempts / maxAttempts) * 8) * projected.scale;
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    const glow = ctx.createRadialGradient(projected.x, projected.y, 0, projected.x, projected.y, radius * 2.6);
    glow.addColorStop(0, color);
    glow.addColorStop(.35, color);
    glow.addColorStop(1, "rgba(7,10,23,0)");
    ctx.globalAlpha = front ? .35 : .08;
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(projected.x, projected.y, radius * 2.6, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalAlpha = front ? 1 : .25;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(projected.x, projected.y, radius, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalCompositeOperation = "source-over";
    if (front) {
      ctx.strokeStyle = "rgba(7,10,23,.72)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(projected.x, projected.y, radius + 0.8, 0, Math.PI * 2);
      ctx.stroke();
      ctx.shadowColor = "rgba(7,10,23,.92)";
      ctx.shadowBlur = 6;
      ctx.font = '500 15px "Cascadia Code", Consolas, monospace';
      ctx.fillStyle = "#eceaf7";
      ctx.textAlign = projected.x >= 360 ? "left" : "right";
      ctx.fillText(shortProvider(item.name), projected.x + (projected.x >= 360 ? 14 : -14), projected.y - 2);
      ctx.font = '500 13px "Cascadia Code", Consolas, monospace';
      ctx.fillStyle = "#c3c0d8";
      ctx.fillText(activityNumber(item.attempts), projected.x + (projected.x >= 360 ? 14 : -14), projected.y + 15);
      ctx.shadowBlur = 0;
    }
    ctx.restore();
  }

  if (!reduce) {
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    const alive = [];
    for (const signal of globeSignals) {
      const progress = (now - signal.start) / 900;
      if (progress < 0) { alive.push(signal); continue; }
      if (progress > 1) continue;
      const index = providers.findIndex((item) => item.provider === signal.provider);
      if (index < 0) continue;
      const lon = (index / Math.max(providers.length, 1)) * Math.PI * 2;
      const lat = 0.18;
      const target = [Math.cos(lat) * Math.cos(lon), Math.sin(lat), Math.cos(lat) * Math.sin(lon)];
      const eased = 1 - (1 - progress) ** 2;
      const point = projectGlobe(target[0] * eased, target[1] * eased, target[2] * eased);
      if (point.z > 0) { alive.push(signal); continue; }
      ctx.beginPath();
      ctx.arc(point.x, point.y, 3.5, 0, Math.PI * 2);
      ctx.fillStyle = signal.outcome === "error" ? "#ffb86b" : globeColors[index % globeColors.length];
      ctx.fill();
      if (progress > .82) {
        ctx.beginPath();
        ctx.arc(point.x, point.y, 3 + (progress - .82) * 90, 0, Math.PI * 2);
        ctx.strokeStyle = signal.outcome === "error" ? "rgba(255,184,107,.4)" : "rgba(201,162,255,.4)";
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      alive.push(signal);
    }
    globeSignals = alive;
    ctx.restore();
  }

  if (layered) {
    ctx.save();
    ctx.shadowColor = "rgba(7,10,23,.9)";
    ctx.shadowBlur = 6;
    ctx.font = '500 13px "Cascadia Code", Consolas, monospace';
    ctx.fillStyle = "#b9b5cc";
    ctx.textAlign = "center";
    ctx.fillText(`${activityNumber(today)} ${today === 1 ? "PETICIÓN HOY" : "PETICIONES HOY"}`, 360, 664);
    ctx.restore();
  } else {
    const glow = ctx.createRadialGradient(360, 360, 20, 360, 360, 120);
    glow.addColorStop(0, "rgba(243,196,255,.55)");
    glow.addColorStop(.45, "rgba(197,139,255,.18)");
    glow.addColorStop(1, "rgba(111,201,247,0)");
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(360, 360, 120, 0, Math.PI * 2);
    ctx.fill();
    const core = ctx.createRadialGradient(345, 342, 4, 360, 360, 62);
    core.addColorStop(0, "#f6d9ff");
    core.addColorStop(.45, "#c58bff");
    core.addColorStop(1, "#6fc9f7");
    ctx.fillStyle = core;
    ctx.beginPath();
    ctx.arc(360, 360, 58, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.font = '500 44px "Cascadia Code", Consolas, monospace';
    ctx.textAlign = "center";
    ctx.fillText(activityNumber(today), 360, 354);
    ctx.fillStyle = "#c3c0d8";
    ctx.font = '500 12px "Cascadia Code", Consolas, monospace';
    ctx.fillText("peticiones hoy", 360, 376);
  }

  ctx.font = '500 15px "Cascadia Code", Consolas, monospace';
  ctx.fillStyle = "#7fe0b0";
  ctx.beginPath();
  ctx.arc(20, 30, 3, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#b9c6ff";
  ctx.textAlign = "left";
  ctx.fillText("REGISTRO LOCAL", 34, 35);
  ctx.textAlign = "right";
  ctx.fillText(`${data ? data.days : 7} DÍAS`, 700, 35);
  ctx.textAlign = "left";
  const tokens = data ? data.totals.input_tokens + data.totals.output_tokens : 0;
  ctx.fillText(`${activityNumber(tokens)} TOKENS`, 34, 688);
  ctx.textAlign = "right";
  ctx.fillText(`${activityNumber(totalAttempts)} PETICIONES`, 700, 688);
  ctx.textAlign = "left";
}

function renderActivity(activity) {
  const today = activity.today;
  const totals = activity.totals;
  const context = activity.context;
  setMetric("today-attempts", activityNumber(today.attempts));
  setMetric("today-unit", today.attempts === 1 ? "petición" : "peticiones");
  setMetric("today-tokens", `${activityNumber(today.input_tokens + today.output_tokens)} tokens · ${activityNumber(today.failed)} fallos`);
  setMetric("total-tokens", activityNumber(totals.input_tokens + totals.output_tokens));
  setMetric("token-split", `${activityNumber(totals.input_tokens)} entrada · ${activityNumber(totals.output_tokens)} salida`);
  setMetric("providers", activityNumber(activity.connected));
  setMetric("paused", activity.paused
    ? `${activityNumber(activity.paused)} ${activity.paused === 1 ? "en pausa" : "en pausas"}`
    : `${activity.providers.length} con actividad · sin pausas`);
  setMetric("context", activityNumber(context.checkpoints + context.workflows + context.subagents + context.checks));
  const checkpoints = `${activityNumber(context.checkpoints)} ${context.checkpoints === 1 ? "punto de control" : "puntos de control"}`;
  const workflows = `${activityNumber(context.workflows)} ${context.workflows === 1 ? "flujo" : "flujos"}`;
  const subagents = `${activityNumber(context.subagents)} ${context.subagents === 1 ? "subagente" : "subagentes"}`;
  const checks = `${activityNumber(context.checks)} ${context.checks === 1 ? "comprobación" : "comprobaciones"}`;
  setMetric("context-split", `${checkpoints} · ${workflows} · ${subagents} · ${checks}`);

  const list = byId("provider-activity");
  if (activity.providers.length) {
    const max = Math.max(...activity.providers.map((item) => item.attempts), 1);
    list.replaceChildren(...activity.providers.map((item) => {
      const row = document.createElement("li");
      row.className = "provider-row";
      const name = document.createElement("span");
      name.className = "provider-row-name";
      name.textContent = item.name;
      const value = document.createElement("span");
      value.className = "provider-row-value";
      value.textContent = `${activityNumber(item.attempts)} · ${activityNumber(item.input_tokens + item.output_tokens)} tok`;
      const bar = document.createElement("span");
      bar.className = "provider-row-bar";
      const fill = document.createElement("span");
      fill.style.width = `${Math.max(6, (item.attempts / max) * 100)}%`;
      bar.append(fill);
      const note = document.createElement("span");
      note.className = "provider-row-note";
      note.textContent = item.failed ? `${activityNumber(item.failed)} fallos` : "Sin fallos";
      row.append(name, value, bar, note);
      return row;
    }));
  } else {
    list.innerHTML = '<li class="empty">Sin actividad todavía.</li>';
  }

  const days = byId("activity-days");
  const maxDay = Math.max(...activity.series.map((item) => item.attempts), 1);
  days.replaceChildren(...activity.series.map((item) => {
    const day = document.createElement("div");
    day.className = "activity-day";
    day.title = `${item.day}: ${activityNumber(item.attempts)} peticiones`;
    const count = document.createElement("span");
    count.className = "activity-day-count";
    count.textContent = item.attempts ? activityNumber(item.attempts) : "";
    const track = document.createElement("span");
    track.className = "activity-day-track";
    const bar = document.createElement("span");
    bar.className = "activity-day-bar";
    bar.style.height = `${Math.max(4, (item.attempts / maxDay) * 100)}%`;
    track.append(bar);
    const label = document.createElement("span");
    label.className = "activity-day-label";
    label.textContent = new Date(`${item.day}T00:00:00Z`).toLocaleDateString("es", {
      weekday: "short", timeZone: "UTC",
    });
    day.append(count, track, label);
    return day;
  }));
  const feed = byId("signal-feed");
  if (feed) {
    if (activity.recent.length) {
      const names = Object.fromEntries(activity.providers.map((item) => [item.provider, item.name]));
      feed.replaceChildren(...activity.recent.slice(0, 6).map((item) => {
        const row = document.createElement("li");
        row.className = "signal-row";
        const dot = document.createElement("span");
        dot.className = `signal-dot ${item.outcome}`;
        const name = document.createElement("span");
        name.className = "signal-name";
        name.textContent = item.name ?? names[item.provider] ?? item.provider;
        const meta = document.createElement("span");
        meta.className = "signal-meta";
        const tokens = (item.input_tokens ?? 0) + (item.output_tokens ?? 0);
        meta.textContent = `${signalTime(item.started)} · ${tokens ? `${activityNumber(tokens)} tok` : "sin tokens"}`;
        row.append(dot, name, meta);
        return row;
      }));
    } else {
      feed.innerHTML = '<li class="empty">Sin señales todavía.</li>';
    }
  }
  renderSphere(activity);
}

async function loadActivity({ force = false } = {}) {
  const section = byId("activity");
  if (!section || section.hidden || activityLoading) return;
  activityLoading = true;
  const button = byId("activity-refresh");
  if (button && force) button.disabled = true;
  try {
    const { data } = await api("/panel/activity");
    const serialized = JSON.stringify(data);
    if (force || serialized !== activityPayload) {
      activityPayload = serialized;
      renderActivity(data);
    }
  } catch (error) {
    const caption = byId("activity-caption");
    if (caption) caption.textContent = error.message;
    if (error.offline || error.status === 401) {
      window.clearInterval(activityTimer);
      activityTimer = 0;
      lockDashboard();
      if (status) status.textContent = "La sesión local terminó. Vuelve a abrir el panel desde Demiurge.";
    }
  } finally {
    activityLoading = false;
    if (button) button.disabled = false;
  }
}

function startActivityPolling() {
  if (activityTimer || !byId("activity")) return;
  activityTimer = window.setInterval(() => {
    if (!document.hidden) loadActivity();
  }, 30000);
}

function lockDashboard() {
  for (const control of [send, model, ...setupControls].filter(Boolean)) control.disabled = true;
  for (const form of forms) form.querySelector('button[type="submit"]').disabled = true;
  const copyLink = byId("copy-session-link");
  if (copyLink) copyLink.hidden = true;
  const openWindow = byId("open-session-window");
  if (openWindow) openWindow.hidden = true;
}

async function startDashboard(token) {
  authorization = token;
  if (token) {
    const panelLink = document.querySelector("[data-panel-link]");
    const homeLink = document.querySelector("[data-panel-home]");
    if (panelLink) panelLink.href = "/panel#access=" + encodeURIComponent(token);
    if (homeLink) homeLink.href = "/#access=" + encodeURIComponent(token);
  }
  try {
    await refresh();
    const activity = byId("activity");
    if (activity) {
      activity.hidden = false;
      await loadActivity();
      startActivityPolling();
    }
    const local = byId("local-connection");
    if (local) local.hidden = true;
    for (const control of setupControls) control.disabled = false;
    sessionStorage.setItem("demiurge-local-access", token);
    const copyLink = byId("copy-session-link");
    if (copyLink) copyLink.hidden = false;
    const openWindow = byId("open-session-window");
    if (openWindow) openWindow.hidden = false;
    return true;
  } catch (error) {
    authorization = "";
    sessionStorage.removeItem("demiurge-local-access");
    lockDashboard();
    const local = byId("local-connection");
    if (local) local.hidden = false;
    status.textContent = error.status === 401
      ? "La sesión local no respondió. Vuelve al chat y pide «Abre la configuración de Demiurge» otra vez."
      : error.message;
    return false;
  }
}

connection?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = connection.querySelector("button");
  button.disabled = true;
  await startDashboard(key.value.trim());
  key.value = "";
  button.disabled = false;
});

for (const form of forms) {
  const button = form.querySelector('button[type="submit"]');
  const remove = form.querySelector("[data-disconnect]");
  const backup = form.querySelector("[data-save-backup]");
  const apiKey = form.elements.namedItem("key");
  const updateKeyHint = apiKey ? bindKeyHint(form, apiKey) : null;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!authorization || button.disabled) return;
    pendingForms.add(form);
    button.disabled = true;
    remove.disabled = true;
    if (backup) backup.disabled = true;
    const isAmd = form.dataset.provider === "amd";
    updateProvider(form, isAmd ? "Probando Token Lab. La conexión puede tardar hasta tres minutos en responder."
      : "Probando una consulta breve…", "");
    const payload = {
      provider: form.dataset.provider,
      key: apiKey?.value.trim(),
      model: form.dataset.savedModel || form.elements.namedItem("model").value.trim() || null,
      automatic: form.elements.namedItem("automatic")?.checked,
    };
    if (apiKey) {
      apiKey.value = "";
      updateKeyHint();
    }
    try {
      const { data: result } = await api("/setup/connect", payload);
      await refresh();
      const totals = result.usage;
      const origin = setupCards?.dataset.origin ?? "";
      const next = origin === "chat" ? " Ya puedes volver a Claude."
        : " Ya puedes probar una consulta en el panel de práctica.";
      const usage = totals.input === null || totals.output === null ? ""
        : ` · Entrada ${totals.input} · Salida ${totals.output} tokens`;
      const message = `Conectado. Prueba completada${usage}.${next}`;
      updateProvider(form, message, "active");
      if (practice) practice.open = true;
    } catch (error) {
      updateProvider(form, error.message, "error");
    } finally {
      pendingForms.delete(form);
      button.disabled = !authorization;
      remove.disabled = false;
      if (backup) backup.disabled = !authorization;
    }
  });
  remove.addEventListener("click", async () => {
    if (!authorization || remove.disabled) return;
    pendingForms.add(form);
    remove.disabled = true;
    button.disabled = true;
    if (backup) backup.disabled = true;
    try {
      await api("/setup/disconnect", { provider: form.dataset.provider });
      await refresh();
      updateProvider(form, "Proveedor desconectado.", "");
    } catch (error) {
      updateProvider(form, error.message, "error");
    } finally {
      pendingForms.delete(form);
      remove.disabled = false;
      button.disabled = !authorization;
      if (backup) backup.disabled = !authorization;
    }
  });
  backup?.addEventListener("click", async () => {
    if (!authorization || pendingForms.has(form)) return;
    const enabled = form.elements.namedItem("automatic").checked;
    pendingForms.add(form);
    backup.disabled = button.disabled = remove.disabled = true;
    try {
      await api("/setup/amd-backup", { enabled });
      await refresh();
      updateProvider(form, enabled ? "AMD habilitado como respaldo." : "AMD queda para uso directo.", "active");
    } catch (error) {
      updateProvider(form, error.message, "error");
    } finally {
      pendingForms.delete(form);
      backup.disabled = button.disabled = remove.disabled = !authorization;
    }
  });

  const editor = form.querySelector("[data-model-actions]");
  if (!editor) continue;
  const modelPicker = form.elements.namedItem("model");
  const buildChoice = form.elements.namedItem("reasoning");
  const fetchModels = editor.querySelector("[data-refresh-models]");
  const saveModel = editor.querySelector("[data-save-model]");
  const modelStatus = editor.querySelector("[data-model-status]");
  modelPicker.addEventListener("change", () => {
    renderReasoning(form, modelPicker.value === form.dataset.savedModel ? form.dataset.savedReasoning : "");
  });
  function lockModelEditor(busy) {
    if (busy) pendingForms.add(form);
    else pendingForms.delete(form);
    for (const control of [fetchModels, saveModel, modelPicker, buildChoice, button, remove, backup].filter(Boolean))
      control.disabled = busy;
  }
  fetchModels.addEventListener("click", async () => {
    if (!authorization || pendingForms.has(form)) return;
    lockModelEditor(true);
    modelStatus.textContent = "Consultando modelos de tu cuenta…";
    try {
      const choice = modelPicker.value;
      const { data } = await api("/setup/models?provider=" + encodeURIComponent(form.dataset.provider));
      const options = data.models.map(({ id, reasoning }) => modelOption(id, reasoning));
      modelPicker.replaceChildren(...options);
      modelPicker.value = options.some((option) => option.value === choice) ? choice : form.dataset.savedModel;
      renderReasoning(form, modelPicker.value === form.dataset.savedModel ? form.dataset.savedReasoning : "");
      modelStatus.textContent = data.source === "provider"
        ? "Catálogo consultado. Puedes probar el modelo que elijas."
        : "El catálogo no respondió. Puedes probar los modelos sugeridos.";
    } catch (error) {
      modelStatus.textContent = error.message;
    } finally {
      lockModelEditor(false);
    }
  });
  saveModel.addEventListener("click", async () => {
    if (!authorization || pendingForms.has(form)) return;
    const model = modelPicker.value;
    const reasoning = buildChoice.value;
    if (model === form.dataset.savedModel && reasoning === form.dataset.savedReasoning) {
      modelStatus.textContent = "El modelo y su ajuste ya están guardados.";
      return;
    }
    lockModelEditor(true);
    modelStatus.textContent = "Probando la nueva configuración…";
    try {
      const choices = modelPicker.selectedOptions[0]?.dataset.reasoning?.split(",").filter(Boolean) ?? [];
      const { data } = await api("/setup/model", { provider: form.dataset.provider, model, reasoning });
      renderModelProfile(form, { ...data, reasoning_options: choices });
      modelStatus.textContent = "Configuración guardada. Se aplicará a las próximas consultas.";
    } catch (error) {
      modelStatus.textContent = error.message + (error.status && error.status !== 409
        ? " Se conserva la configuración anterior." : " Reabre el panel para comprobar qué quedó guardado.");
    } finally {
      lockModelEditor(false);
    }
  });
}

let lastHeartbeat = 0;
function noteActivity() {
  if (!authorization || document.hidden) return;
  const now = Date.now();
  if (now - lastHeartbeat < 60000) return;
  lastHeartbeat = now;
  api("/setup/heartbeat").catch(() => {});
}
for (const event of ["pointerdown", "keydown", "input", "change"]) {
  document.addEventListener(event, noteActivity, { passive: true });
}

const access = new URLSearchParams(location.hash.slice(1)).get("access");
if (access) {
  history.replaceState(null, "", location.pathname);
}
const browserToken = access || sessionStorage.getItem("demiurge-local-access") || "";
const panelLink = document.querySelector("[data-panel-link]");
if (panelLink && browserToken) panelLink.href = "/panel#access=" + encodeURIComponent(browserToken);
const homeLink = document.querySelector("[data-panel-home]");
if (homeLink && browserToken) homeLink.href = "/#access=" + encodeURIComponent(browserToken);
if (setupCards) {
  // The local server sets an HttpOnly session cookie on the first load, so a
  // fixed URL reopened on its own still authenticates and shows the key forms.
  startDashboard(browserToken);
} else if (browserToken) {
  startDashboard(browserToken);
}

byId("copy-session-link")?.addEventListener("click", async () => {
  const field = byId("setup-session-link");
  const message = byId("copy-session-status");
  try {
    const link = authorization
      ? `${location.origin}${location.pathname}#access=${encodeURIComponent(authorization)}`
      : (await api("/setup/session-link")).data.url;
    field.value = link;
    if (!navigator.clipboard?.writeText) throw new Error("Clipboard API unavailable");
    await navigator.clipboard.writeText(link);
    field.hidden = true;
    message.textContent = "Enlace copiado. Funciona mientras esta sesión local siga activa.";
  } catch {
    field.hidden = false;
    field.focus();
    field.select();
    message.textContent = "Enlace seleccionado. Pulsa Ctrl+C para copiarlo; deja Demiurge abierto para usarlo.";
  }
});

byId("open-session-window")?.addEventListener("click", async () => {
  const message = byId("copy-session-status");
  try {
    const opened = (await api("/setup/open-window")).data.opened;
    message.textContent = opened
      ? "Se abrió Demiurge en una ventana nueva. Esta ventana también seguirá disponible."
      : "No se pudo abrir el navegador. Usa «Copiar enlace» y ábrelo en una ventana nueva.";
  } catch (error) {
    message.textContent = error.message;
  }
});

byId("run-exercise")?.addEventListener("click", async () => {
  const button = byId("run-exercise");
  const message = byId("exercise-status");
  const answer = byId("exercise-answer");
  const route = byId("exercise-route");
  button.disabled = true;
  route.replaceChildren();
  answer.textContent = "";
  message.textContent = "Preparando la práctica…";
  try {
    const exercise = byId("exercise").value;
    const { data } = await api("/setup/rehearsal?exercise=" + encodeURIComponent(exercise));
    message.textContent = `Solicitudes simuladas: ${data.simulated_requests} · Solicitudes reales: ${data.real_requests}`;
    renderRoute(route, data.route, { "proveedor-a": "Proveedor A", "proveedor-b": "Proveedor B" });
    answer.textContent = data.reply || "En ese caso puedes esperar a que vuelva la cuota o elegir un modelo local.";
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = !authorization;
  }
});

byId("show-config")?.addEventListener("click", async () => {
  const chooser = byId("mcp-client");
  const status = byId("config-status");
  const output = byId("client-config");
  const label = byId("client-config-label");
  output.hidden = label.hidden = true;
  status.textContent = "";
  try {
    const result = await api("/setup/mcp-config?client=" + encodeURIComponent(chooser.value));
    output.value = result.data.content;
    output.hidden = label.hidden = false;
    output.focus();
    output.select();
  } catch (error) {
    status.textContent = error.message;
  }
});

byId("activity-refresh")?.addEventListener("click", () => loadActivity({ force: true }));

byId("reset-chat")?.addEventListener("click", () => {
  historyMessages = [];
  byId("result").hidden = true;
  showRoute([]);
  status.textContent = "Conversación nueva.";
});

function chatInput(question) {
  const messages = [...historyMessages.slice(-10), { role: "user", content: question }];
  while (messages.length > 1 && messages.reduce((size, item) => size + item.content.length, 0) > 32000) {
    messages.splice(0, 2);
  }
  return messages;
}

chat?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = byId("question").value.trim();
  if (!authorization || !question || send.disabled) return;
  send.disabled = true;
  byId("reset-chat").disabled = true;
  byId("result").hidden = true;
  showRoute([]);
  status.textContent = "Esperando al proveedor…";
  const messages = chatInput(question);
  try {
    const { data: response, provider, route } = await api("/v1/chat/completions", {
      model: model.value,
      messages,
      max_completion_tokens: 512,
    });
    const answer = response.choices[0].message.content;
    historyMessages = [...messages, { role: "assistant", content: answer }];
    byId("answer").textContent = answer;
    byId("source").textContent = provider
      ? provider.split(",").map((id) => names[id] ?? id).join(" · ")
      : "";
    byId("usage").textContent = response.usage
      ? `Tokens de entrada ${response.usage.prompt_tokens} · Salida ${response.usage.completion_tokens}`
      : "El proveedor no reportó el uso completo.";
    byId("result").hidden = false;
    showRoute(route);
    status.textContent = "";
    loadActivity({ force: true });
  } catch (error) {
    showRoute(error.route ?? []);
    status.textContent = error.message;
    loadActivity({ force: true });
  } finally {
    send.disabled = model.disabled;
    byId("reset-chat").disabled = false;
  }
});

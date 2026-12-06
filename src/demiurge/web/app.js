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

async function api(path, body) {
  const headers = {};
  if (authorization) headers.Authorization = "Bearer " + authorization;
  const options = body === undefined ? { headers } : {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  options.credentials = "same-origin";
  const response = await fetch(path, options);
  const data = await response.json();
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
    if (setupProvider) picker.closest(".model-options").open = true;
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
    const available = setup.profiles.filter((entry) => names[entry.provider]);
    status.textContent = available.length
      ? "Tus conexiones están marcadas en sus fichas. Puedes añadir otra clave en cualquier proveedor."
      : "Elige una ficha y pega tu clave para conectar tu primer proveedor.";
  }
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
  try {
    await refresh();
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
      const next = setupProvider ? " Ya puedes volver a Claude." : " Ya puedes usar el chat.";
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

const access = new URLSearchParams(location.hash.slice(1)).get("access");
if (access) {
  history.replaceState(null, "", location.pathname);
}
const browserToken = access || sessionStorage.getItem("demiurge-local-access") || "";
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
  } catch (error) {
    showRoute(error.route ?? []);
    status.textContent = error.message;
  } finally {
    send.disabled = model.disabled;
    byId("reset-chat").disabled = false;
  }
});

"use strict";

const byId = (id) => document.getElementById(id);
const setNotice = (message) => { byId("notice").textContent = message; };
const possibleKey = /-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|(?:sk-|nvapi-|gh[pousr]_|github_pat_|AKIA)[\w-]{16,}/i;
const examples = {
  application: ["Una aplicación web para organizar mis tareas.", "Añadir una tarea, rechazar entradas vacías y conservar la lista al recargar."],
  marketing: ["Una página para presentar una panadería de barrio.", "Explicar la oferta y abrir el menú desde un enlace de la página."],
  community: ["Una página con actividades para mi comunidad.", "Mostrar la próxima actividad con fecha, hora y lugar."],
};
let task = null;
let capsule = null;
let previous = null;

function clearPreview() {
  capsule = null;
  byId("result").hidden = true;
}

function invalidatePrompt() {
  task = null;
  byId("prompt-area").hidden = true;
  byId("review-area").hidden = true;
  byId("reply").value = "";
  clearPreview();
}

byId("recipe").addEventListener("change", (event) => {
  const example = examples[event.target.value];
  if (example) {
    previous = null;
    byId("resume-file").value = "";
    [byId("goal").value, byId("criterion").value] = example;
    invalidatePrompt();
    byId("goal").focus();
  }
});
for (const field of ["goal", "criterion"]) byId(field).addEventListener("input", invalidatePrompt);
byId("reply").addEventListener("input", clearPreview);

byId("resume-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  const selection = event.target;
  if (!file) return;
  try {
    if (file.size > 32768) throw new Error("Cápsula demasiado grande.");
    const data = JSON.parse(await file.text());
    if (selection.files[0] !== file) return;
    if (!data || data.schema !== "demiurge-resume/1" || !validText(data.goal, 400)
        || !validText(data.criterion, 220) || !validText(data.next_step, 240)
        || !Array.isArray(data.constraints) || data.constraints.length > 4
        || !data.constraints.every((item) => validText(item, 180)) || !Array.isArray(data.observations)
        || data.observations.length > 10 || !data.observations.every((row) => row && Number.isInteger(row.task)
          && row.task >= 1 && row.task <= 10 && ["passed", "failed"].includes(row.outcome)
          && typeof row.artifact_sha256 === "string" && /^[0-9a-f]{64}$/.test(row.artifact_sha256))) {
      throw new Error("Cápsula inválida.");
    }
    const goal = shorten(data.goal, 240);
    const criterion = shorten(data.criterion, 155);
    previous = { goal, criterion, constraints: data.constraints, nextStep: data.next_step, observations: data.observations };
    byId("goal").value = goal;
    byId("criterion").value = criterion;
    byId("recipe").value = "";
    invalidatePrompt();
    setNotice("Plan cargado. Revisa el objetivo y genera una petición para el chat que elijas.");
    byId("goal").focus();
  } catch {
    if (selection.files[0] !== file) return;
    previous = null;
    invalidatePrompt();
    setNotice("Elige una cápsula creada con agent-export.");
  }
});

function shorten(value, limit) {
  return value.length <= limit ? value : value.slice(0, limit - 1).trimEnd() + "…";
}

byId("prepare").addEventListener("click", () => {
  const goal = byId("goal").value.trim();
  const criterion = byId("criterion").value.trim();
  if (!goal || !criterion) {
    byId(goal ? "criterion" : "goal").focus();
    return setNotice("Escribe el objetivo y cómo lo comprobarás.");
  }
  if (!validText(goal, 240) || !validText(criterion, 155)) return setNotice("Revisa la extensión de los campos y retira cualquier credencial.");
  task = { goal, criterion };
  const currentGoal = previous && previous.goal === goal && previous.criterion === criterion;
  const context = [];
  if (currentGoal && previous.constraints.length) context.push(`Restricciones vigentes: ${previous.constraints.join(" · ")}`);
  if (currentGoal) context.push(`Paso pendiente en el plan guardado: ${previous.nextStep}`);
  if (previous && previous.observations.length) {
    context.push("Evidencia histórica que corresponde a versiones concretas. Revisa su vigencia antes de utilizarla.");
    context.push(...previous.observations.map((row) =>
      `Tarea ${row.task} ${row.outcome === "passed" ? "aprobada" : "por corregir"}, SHA-256 ${row.artifact_sha256}`));
  }
  byId("prompt").value = [
    "Ayúdame a preparar una primera entrega pequeña. Conserva mi objetivo y mi criterio.",
    `Objetivo: ${goal}`,
    `Cómo lo comprobaré: ${criterion}`,
    ...context,
    "Devuelve solo un objeto JSON con proposals (hasta dos cadenas, de hasta 160 caracteres cada una) y next_step (una cadena de hasta 240 caracteres).",
    "En proposals sugiere pasos o comprobaciones concretas. En next_step indica la primera acción. Describe las pruebas como pendientes.",
  ].join("\n\n");
  byId("prompt-area").hidden = false;
  byId("review-area").hidden = false;
  setNotice("Petición lista. Revísala y pégala en el chat que elijas.");
  byId("prompt").focus();
});

byId("copy").addEventListener("click", async () => {
  const prompt = byId("prompt");
  try {
    await navigator.clipboard.writeText(prompt.value);
    setNotice("Petición copiada.");
  } catch {
    prompt.focus();
    prompt.select();
    setNotice("Petición seleccionada. Cópiala con Ctrl+C o Comando+C.");
  }
});

function validText(value, limit) {
  return typeof value === "string" && value.trim().length > 0 && value.trim().length <= limit && !possibleKey.test(value) && !value.includes("\0");
}

byId("review").addEventListener("click", () => {
  clearPreview();
  if (!task) return setNotice("Genera la petición primero.");
  try {
    const raw = byId("reply").value.trim();
    const fenced = raw.match(/^```(?:json)?\s*\r?\n([\s\S]+)\r?\n```$/i);
    const answer = JSON.parse(fenced ? fenced[1] : raw);
    if (!answer || Object.keys(answer).sort().join(",") !== "next_step,proposals"
        || !Array.isArray(answer.proposals) || answer.proposals.length > 2
        || !answer.proposals.every((item) => validText(item, 160)) || !validText(answer.next_step, 240)) {
      throw new Error("Formato de propuesta inválido.");
    }
    capsule = { schema: "demiurge-continuation/1", ...task, proposals: answer.proposals, next_step: answer.next_step };
    const items = capsule.proposals.map((proposal) => {
      const row = document.createElement("li");
      row.textContent = proposal;
      return row;
    });
    byId("proposals").replaceChildren(...items);
    byId("next-step").textContent = capsule.next_step;
    byId("result").hidden = false;
    setNotice("Propuesta lista para revisar. Descarga la cápsula si quieres retomarla en Demiurge.");
  } catch {
    setNotice("Pega el JSON con proposals y next_step. Revisa los límites de texto y retira cualquier credencial.");
    byId("reply").focus();
  }
});

byId("save").addEventListener("click", () => {
  if (!capsule) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(capsule, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "demiurge-continuacion.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  setNotice("Cápsula preparada. Puedes importarla desde Demiurge en un cliente local.");
});

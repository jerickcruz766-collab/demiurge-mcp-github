#!/usr/bin/env node
"use strict";

const { spawnSync } = require("node:child_process");
const python = process.env.DEMIURGE_PYTHON || (process.platform === "win32" ? "python" : "python3");
const result = spawnSync(python, ["-m", "demiurge", ...process.argv.slice(2)], { stdio: "inherit" });
if (result.error) {
  console.error("No se pudo iniciar Python. Instala Demiurge en Python o indica DEMIURGE_PYTHON.");
}
process.exitCode = result.status ?? 1;

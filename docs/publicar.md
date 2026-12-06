# Preparar y publicar Demiurge MCP beta.20

Esta guía prepara el lanzamiento en el repositorio público existente. El paquete beta.20 está generado localmente; la publicación de GitHub Release todavía debe hacerse desde la cuenta propietaria del repositorio.

## 1. Revisar el repositorio

En GitHub Desktop, abre la carpeta `demiurge-mcp-github` y confirma:

- La rama actual es `main` y el origen apunta a `jerickcruz766-collab/demiurge-mcp-github`.
- El banner `docs/assets/demiurge-banner.png` se conserva.
- El árbol de cambios solo incluye los archivos que quieres enviar.
- Los paquetes de `dist/` están excluidos del historial Git.

Si estos cambios deben entrar en el historial, usa únicamente este resumen: **the merge mcp beta 20**.

Guarda el commit en `main` y pulsa **Push origin**. Comprueba en GitHub que el commit ya aparece antes de crear la Release. No reescribas ni elimines los commits existentes.

## 2. Verificar los artefactos locales

Los archivos están en `dist/0.1.0-beta.20/`:

- `demiurge-0.1.0-beta.20.mcpb` — extensión para Claude Desktop.
- `Demiurge-Portatil.html` — cápsula portátil sin instalación.
- `SHA256SUMS.txt` — hashes para comprobar la integridad de ambos archivos.

Antes de adjuntarlos, valida que el hash calculado de cada archivo coincida con `SHA256SUMS.txt`. El MCPB beta.20 esperado es `4065478fc133cd8f897aec1a7fd7a77b3873ce04dd05c28a655a72a85b508b4b`.

## 3. Crear la GitHub Release

En GitHub, abre **Releases → Draft a new release** y completa:

- **Tag:** `v0.1.0-beta.20`.
- **Target:** el commit de `main` que contiene la versión beta.20.
- **Título:** `Demiurge MCP beta.20`.
- Marca **Set as a pre-release**.
- Copia las notas listas de [notas-release-beta20.md](notas-release-beta20.md) en el cuerpo de la Release.
- Adjunta los tres archivos de `dist/0.1.0-beta.20/`.

Comprueba que los tres adjuntos aparezcan en el borrador y que la etiqueta apunte al commit previsto. Publicar la Release hará los instaladores visibles públicamente. El README ya enlaza a la página Releases; por eso la descarga no funcionará hasta que la Release esté publicada.

## 4. Criterios de salida

La publicación queda lista cuando la página pública muestra el título y la etiqueta correctos, los tres adjuntos se pueden descargar, los hashes coinciden y el enlace de descargas del README abre esa Release. No anuncies como validados todavía los recorridos con personas principiantes, clientes de IA reales, NVDA ni los resultados de ahorro de uso.

El flujo **Verify** de GitHub Actions comprueba Windows, macOS y Linux con Python 3.10 y 3.13 al subir una rama o abrir una solicitud de cambios. Consulta [la evidencia local](verificacion.md) para distinguir comprobaciones automatizadas de pruebas de integración.

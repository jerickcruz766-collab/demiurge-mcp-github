# Preparar y publicar una versión

Esta guía describe el lanzamiento en el repositorio público. Los artefactos se generan localmente; la publicación de la Release se hace desde la cuenta propietaria del repositorio.

## 1. Revisar la versión

- Actualiza `version` en `pyproject.toml` y `package.json` con el mismo valor.
- Añade o actualiza `docs/notas-release-<versión>.md` con los cambios y las comprobaciones de esa versión.
- Confirma que `dist/<versión>/` contiene el paquete MCPB, `Demiurge-Portatil.html` y `SHA256SUMS.txt`.
- Ejecuta la suite completa y el flujo **Verify** de GitHub Actions antes de etiquetar.

## 2. Revisar el repositorio

En GitHub Desktop, abre la carpeta `demiurge-mcp-github` y confirma:

- La rama actual es `main` y el origen apunta a `jerickcruz766-collab/demiurge-mcp-github`.
- El banner `docs/assets/demiurge-banner.png` se conserva.
- El árbol de cambios solo incluye los archivos que quieres enviar.
- Los paquetes de `dist/` están excluidos del historial Git.

Guarda el commit en `main` y pulsa **Push origin**. Comprueba en GitHub que el commit aparece antes de crear la Release. No reescribas ni elimines los commits existentes.

## 3. Verificar los artefactos locales

Los archivos están en `dist/<versión>/`:

- `demiurge-<versión>.mcpb`: extensión para Claude Desktop.
- `Demiurge-Portatil.html`: cápsula portátil sin instalación.
- `SHA256SUMS.txt`: hashes para comprobar la integridad de ambos archivos.

Antes de adjuntarlos, valida que el hash calculado de cada archivo coincida con `SHA256SUMS.txt`.

## 4. Crear la GitHub Release

En GitHub, abre **Releases → Draft a new release** y completa:

- **Tag:** `v<versión>`.
- **Target:** el commit de `main` que contiene esa versión.
- **Título:** `Demiurge MCP <versión>`.
- Marca **Set as a pre-release**.
- Copia las notas de `docs/notas-release-<versión>.md` en el cuerpo de la Release.
- Adjunta los tres archivos de `dist/<versión>/`.

Comprueba que los tres adjuntos aparezcan en el borrador y que la etiqueta apunte al commit previsto. Publicar la Release hará los instaladores visibles públicamente. El README enlaza a la página Releases; por eso la descarga no funcionará hasta que la Release esté publicada.

## 5. Criterios de salida

La publicación queda lista cuando la página pública muestra el título y la etiqueta correctos, los tres adjuntos se pueden descargar, los hashes coinciden y el enlace de descargas del README abre esa Release. Los recorridos con personas principiantes, clientes de IA reales, NVDA y los resultados de ahorro de uso se anuncian solo cuando estén validados.

El flujo **Verify** de GitHub Actions comprueba Windows, macOS y Linux con Python 3.10 y 3.13 al subir una rama o abrir una solicitud de cambios. Consulta [la evidencia local](verificacion.md) para distinguir comprobaciones automatizadas de pruebas de integración.

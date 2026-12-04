# Actualizar y publicar Demiurge MCP en GitHub

## Actualizar el repositorio existente

La carpeta de publicación conserva su historial Git. Para enviar estos cambios desde GitHub Desktop:

1. Abre GitHub Desktop y elige **File → Add Local Repository** si todavía no aparece.
2. Selecciona la carpeta local de este repositorio y confirma que la rama actual sea `main` y que el origen sea el repositorio Demiurge que ya publicaste.
3. Revisa los archivos bajo **Changes**. La beta incluye código, pruebas y documentación. Los paquetes de `dist/` están excluidos del repositorio.
4. Escribe un resumen claro, por ejemplo **Actualiza Demiurge a beta.19**, y guarda el commit en `main`.
5. Pulsa **Push origin** para enviar el commit al GitHub existente.

No uses **Publish repository** para crear otro repositorio si este ya tiene origen remoto. Si `origin` no coincide con tu repositorio Demiurge, detente y revisa la carpeta abierta en GitHub Desktop antes de publicar.

## Publicar el paquete de escritorio

Después de subir el código, abre **Releases → Draft a new release** en el repositorio existente. Usa la etiqueta `v0.1.0-beta.19`, marca el lanzamiento como preliminar y utiliza el apartado beta.19 de [CHANGELOG.md](../CHANGELOG.md) como notas. Adjunta estos archivos generados en la carpeta de desarrollo:

- `dist/0.1.0-beta.19/demiurge-0.1.0-beta.19.mcpb`
- `dist/0.1.0-beta.19/SHA256SUMS.txt`

Los paquetes no se guardan dentro del historial Git. Se adjuntan al lanzamiento para que el repositorio conserve el código y cada versión publicada conserve su paquete y hash. Consulta [gestión de lanzamientos en GitHub](https://docs.github.com/en/repositories/releasing-projects-in-a-repository/managing-releases-in-a-repository).

El flujo **Verify** comprueba Windows, macOS y Linux con Python 3.10 y 3.13 al subir una rama o abrir una solicitud de cambios. Revisa [la evidencia local](verificacion.md) para distinguir lo probado de lo que sigue pendiente.

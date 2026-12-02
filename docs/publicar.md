# Publicar Demiurge MCP en GitHub

Abre la carpeta de este repositorio en GitHub Desktop desde **File → Add Local Repository**. Crea el commit inicial en `main` y usa **Publish repository**. El nombre recomendado es `demiurge-mcp`. GitHub toma el banner del README desde `docs/assets/demiurge-banner.png`. [Agregar un repositorio local en GitHub Desktop](https://docs.github.com/en/desktop/adding-and-cloning-repositories/adding-a-repository-from-your-local-computer-to-github-desktop)

Para publicar el paquete, crea un lanzamiento preliminar con la etiqueta `v0.1.0-beta.16`. Usa [el historial de cambios](../CHANGELOG.md) como notas y adjunta `demiurge-0.1.0-beta.16.mcpb` y `SHA256SUMS.txt`. Los artefactos se distribuyen como archivos del lanzamiento. El historial de Git conserva el código, las pruebas y la documentación. [Gestionar lanzamientos en GitHub](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

El flujo **Verify** comprueba Windows, macOS y Linux con Python 3.10 y 3.13 cuando la rama se sube o se abre una solicitud de cambios. Consulta [la evidencia local](verificacion.md) para distinguir qué se verificó antes de publicar.

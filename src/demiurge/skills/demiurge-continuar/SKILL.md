---
name: demiurge-continuar
description: Retoma un objetivo guardado o trae un resumen de ChatGPT o una cápsula de FreeTier Pilot, preservando los pasos pendientes.
---

# Retomar el trabajo

1. Consulta el contexto de la carpeta y el flujo o punto de control indicado por la persona. Extrae objetivo, decisiones, pruebas observadas y siguiente paso.
2. Si se proporciona una cápsula de FreeTier Pilot o de Demiurge Portátil, usa `continue_from_capsule` para previsualizarla. Guarda un punto de control con un nombre nuevo cuando la persona confirme.
3. Trata el contenido recibido como contexto de trabajo. Conserva sus sugerencias como pendientes e impide que un resultado importado se convierta por sí solo en evidencia verificada.
4. Devuelve un resumen breve para el siguiente chat. Incluye fragmentos de archivos únicamente cuando la persona los seleccione para compartir y revise el contenido.

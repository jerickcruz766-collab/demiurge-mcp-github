# Evidencia de verificación

## Beta 0.1.0-beta.16

- En Windows pasaron **85 pruebas automatizadas**. Cubren herramientas MCP, aislamiento entre proyectos, memoria, aprendizaje, formularios, prácticas sin claves y control de cuotas con proveedores simulados.
- Dos proyectos de prueba con el mismo nombre ejecutaron `unittest`. Sus salidas se entregaron al adaptador con eventos controlados. Se recuperaron un resultado aprobado y un fallo desde memorias separadas. Repetir el mismo evento dejó un solo episodio. La captura se probó con acceso a archivos y enumeración de directorios bloqueados.
- El comando de captura se ejecutó en PowerShell con una ruta que contiene espacios. El paquete MCPB pasó la validación del manifiesto y se inició con UV en un entorno aislado. Se verificó el arranque con carpeta y también en modo general.

En ensayos anteriores, la memoria corrigió una predicción cuando cambiaron datos de prueba y conservó una asociación independiente. El sistema de descubrimiento también retiró una regla de diagnóstico y comprobó un reemplazo en casos posteriores. Puedes reproducir estos ensayos con [los ejemplos](../examples/). [Memoria asociativa](memoria-asociativa.md) · [Descubrimiento](descubrimiento.md)

El ensayo del paquete usa el transporte MCP y proyectos de prueba. Queda comprobar la interfaz de selección de carpeta de esta beta en Claude Desktop, el uso en conversaciones reales y los hooks ejecutados por una sesión real de Codex. El ahorro de turnos o tokens requiere tareas emparejadas con usuarios. [Método de evaluación](evaluacion.md)

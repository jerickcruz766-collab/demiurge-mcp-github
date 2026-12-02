# Privacidad

Las guías, los planes, la práctica y la memoria de un proyecto funcionan localmente. Los resultados y puntos de control se guardan en una base SQLite del equipo. Las claves de proveedor se guardan mediante el almacén de credenciales del sistema, fuera de SQLite.

En una instalación por carpeta, cada proyecto tiene su propia memoria. El hook de Codex conserva un resumen de las pruebas que reconoce, con tipo, resultado, origen de la evidencia y fecha. La deduplicación usa una huella de la llamada. El texto original del comando y su salida quedan fuera del registro. [Memoria por proyecto](docs/memoria-por-proyecto.md)

Las consultas que decides delegar se envían al proveedor que hayas conectado. En el flujo de delegación asistida puedes revisar el destino y el contenido antes del envío. Comparte imágenes solo con la autorización local de un uso. Cada proveedor aplica sus condiciones y retención al contenido recibido. [Arquitectura](docs/arquitectura.md) · [Proveedores](docs/proveedores.md)

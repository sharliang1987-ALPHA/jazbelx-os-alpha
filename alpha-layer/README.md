# ALPHA OS — Product Layer

Capa versionada de personalización que se superpone al archivo fuente upstream extraído durante CI. No modifica directamente la fuente original del ZIP: se aplica como overlay y se valida antes de construir.

La marca del producto es ALPHA OS, con la firma by Jazbelx Labs. Incluye identidad visual, manifiesto de paquetes, escritorio ligero, ALPHA ASSISTANT y el núcleo local ALPHA AGENT.

ALPHA ASSISTANT usa Tkinter y se conecta al API local del Agent; este enruta las conversaciones al endpoint OpenAI-compatible de Jan en loopback. Jan Desktop, los modelos y sus pesos no se instalan ni descargan automáticamente: deben estar disponibles y configurarse aparte.

El Agent integra memoria continua SQLite con compactación semanal, registro de tareas/workflows, permisos iniciales y lectura controlada del workspace. Puede importar snapshots públicos de GitHub y analizar sus metadatos sin ejecutar su código. La ejecución arbitraria de shell, navegador, voz, percepción de imágenes, sincronización móvil y Cloud permanecen desactivados.

El motor Rust curado ALPHA MEMORY no se incluye todavía en la imagen; su lockfile y build offline siguen pendientes. La memoria continua del Agent funciona de forma independiente. Los dos videos MP4 del usuario tampoco están incorporados todavía.

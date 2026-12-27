# ALPHA MODEL ENGINE — contrato técnico v0.1

**Estado:** contrato de arquitectura para revisión e implementación por etapas.  
**Implementación:** no existe todavía un motor nativo de inferencia funcional ni se afirma compatibilidad efectiva con modelos.  
**Repositorio:** `sharliang1987-ALPHA/jazbelx-os-alpha`  
**Rama:** `implementation/alpha-model-engine-contract-v1`

## 1. Propósito

ALPHA MODEL ENGINE será el subsistema local de JAZBELX LABS responsable de cargar modelos, preparar entradas y ejecutar inferencia. Debe operar sin depender de Jan, Ollama, servicios cloud ni APIs de proveedores externos.

La independencia del producto no impide estudiar formatos y documentación públicos ni utilizar especificaciones abiertas. Cualquier biblioteca de terceros que se considere deberá pasar revisión de licencia, seguridad, procedencia, mantenimiento y posibilidad de compilar offline. Ninguna dependencia externa se convierte en requisito obligatorio por defecto.

El motor no reemplaza ALPHA AGENT, ALPHA MEMORY, ALPHA MODEL ROUTER ni ALPHA RUNTIME:
- **AGENT** coordina conversación, planificación y herramientas.
- **MODEL ROUTER** elige el modelo y aplica políticas de contexto/solicitud.
- **MODEL ENGINE** ejecuta inferencia y administra los recursos del modelo.
- **MEMORY** administra datos y recuerdos autorizados; no ejecuta modelos.
- **RUNTIME** será responsable del aislamiento de workloads; no es un backend de inferencia.

## 2. Principios obligatorios

1. Local-first y offline-first. No enviar prompts, historiales, embeddings ni telemetría fuera del dispositivo.
2. Sin fallback cloud automático. Si el motor local no está disponible, devolver un error explícito.
3. Fail-closed ante modelos inválidos, formatos desconocidos, falta de memoria o límites no aplicables.
4. No ejecutar código incluido dentro de un archivo de modelo.
5. No modificar ni sobrescribir el archivo original del modelo.
6. Límites explícitos de memoria, contexto, tokens de salida, concurrencia y tiempo.
7. Cancelación cooperativa y terminación limpia de solicitudes.
8. Reproducibilidad: registrar versión del motor, arquitectura, tokenizer, cuantización y hash del modelo.
9. Sin privilegios root, setuid ni acceso innecesario al host.
10. No declarar soporte de una arquitectura, cuantización o acelerador hasta superar sus pruebas de conformidad.

## 3. Alcance v0.1

La primera implementación verificable será pequeña y CPU-only. Su objetivo es demostrar el ciclo completo de inferencia con un modelo pequeño compatible, no alcanzar todavía el rendimiento ni el tamaño objetivo de hardware futuro.

Incluye:
- lector binario acotado y validador de contenedor GGUF;
- inventario de metadatos, arquitectura, dimensiones, tokenizer y tensores;
- validación de offsets, tamaños, alineación y límites antes de mapear o leer tensores;
- tokenizer y detokenizer para la primera arquitectura soportada;
- backend CPU de referencia;
- generación autoregresiva token por token;
- muestreo determinista y configurable;
- API local versionada;
- pruebas de integridad, errores, límites y regresión.

Fuera de v0.1:
- GPU CUDA/Vulkan;
- ejecución multiusuario o multi-tenant;
- entrenamiento o fine-tuning;
- carga de adaptadores LoRA;
- modelos multimodales, audio, visión y vídeo;
- speculative decoding, batching continuo y distribución multi-GPU;
- ejecución de código del modelo;
- descarga automática de pesos;
- compatibilidad universal con todas las variantes GGUF.

## 4. Formato de modelo y compatibilidad

### 4.1 Contenedor

GGUF será el primer formato de intercambio objetivo por ser documentado y apto para modelos cuantizados. El soporte inicial se limita a una versión de formato y a los tipos de tensor expresamente implementados y probados.

El parser debe:
- comprobar magic, versión, número de metadatos y número de tensores;
- imponer límites máximos antes de reservar memoria;
- validar claves, tipos, longitudes, offsets y alineación;
- rechazar overflow aritmético, offsets fuera de archivo, solapamientos inválidos y dimensiones incoherentes;
- rechazar tipos de tensor no soportados;
- evitar deserialización ejecutable y nunca interpretar metadatos como instrucciones;
- verificar hash SHA-256 antes de registrar el modelo.

### 4.2 Arquitectura inicial

La primera familia objetivo será una arquitectura Transformer decoder-only compatible con el esquema de metadatos y tokenizer implementado. La arquitectura exacta se declarará en el registro de compatibilidad solo después de añadir fixtures reales y pruebas de logits/tokenización.

No se asumirá que todos los modelos llamados Llama, Qwen, Mistral u otros son intercambiables. Cada familia requiere validar configuración, RoPE, normalización, atención, vocabulario, tokens especiales y formato de tensores.

### 4.3 Cuantización

El backend CPU solo anunciará los tipos cuantizados para los que existan:
- decodificador de bloques validado;
- pruebas de valores conocidos;
- comparación numérica contra una implementación de referencia independiente;
- pruebas de límites y archivos malformados.

Los tipos no soportados deben devolver `unsupported_tensor_type`; nunca interpretarse como FP16/FP32 por aproximación.

## 5. Arquitectura interna

Componentes lógicos:

- **Model Registry:** inventario de modelos aprobados, hash, versión, arquitectura, tokenizer y capacidades.
- **Model File Validator:** validación estructural y límites de recursos.
- **Model Loader:** lectura/mapeo seguro de tensores, sin modificar el original.
- **Tokenizer:** encode/decode y tokens especiales.
- **Graph Builder:** construcción de operaciones a partir de una arquitectura registrada, no de código arbitrario del archivo.
- **Tensor Core:** operaciones numéricas y gestión de buffers.
- **CPU Backend:** implementación de referencia portable.
- **Sampler:** greedy, temperature, top-k y top-p con parámetros validados.
- **KV Cache:** memoria de atención acotada por contexto y política de eviction explícita; no crecer sin límite.
- **Scheduler:** límites de concurrencia, cancelación y colas acotadas.
- **API Server:** interfaz local autenticada para Agent/Router.
- **Diagnostics:** métricas locales sin prompts ni contenido sensible.

Separación de crates propuesta:
- `alpha-model-format`: parser y validación GGUF.
- `alpha-tokenizer`: tokenización y tokens especiales.
- `alpha-tensor`: tipos, buffers y operaciones numéricas.
- `alpha-model-cpu`: kernels CPU.
- `alpha-model-runtime`: carga, grafo, KV cache, sampler y generación.
- `alpha-model-api`: protocolo local y ciclo de vida del servicio.

La separación podrá ajustarse tras inspeccionar el workspace Rust existente; no crear crates duplicados si ya existe un componente equivalente.

## 6. Contrato de API

La interfaz lógica será versionada como `/v1`. El primer adaptador compatible con los clientes existentes podrá exponer:
- `GET /v1/health`
- `GET /v1/models`
- `POST /v1/chat/completions`

Requisitos:
- escuchar exclusivamente en loopback o, preferentemente, socket Unix local;
- autenticación obligatoria para clientes locales;
- límite de tamaño de cuerpo y mensajes;
- timeout, cancelación y límites de tokens;
- no aceptar URLs de modelos ni rutas arbitrarias en peticiones;
- el identificador del modelo debe resolver a una entrada del Model Registry;
- no registrar prompts, tokens generados ni secretos en logs;
- respuestas de error estables: `model_not_found`, `model_invalid`, `unsupported_architecture`, `unsupported_tensor_type`, `resource_limit`, `engine_unavailable`, `request_cancelled`.

Para conservar compatibilidad con el Agent actual, el endpoint OpenAI-compatible será una fachada del contrato ALPHA, no una dependencia de un proveedor externo. La dirección `127.0.0.1:8766` es una reserva de integración, no evidencia de que exista un servidor escuchando.

## 7. Gestión de memoria y recursos

Antes de cargar un modelo, calcular una estimación conservadora de:
- bytes del archivo y tensores;
- memoria residente/mapeada;
- KV cache según contexto, capas, cabezas y tipo de dato;
- buffers temporales de operaciones;
- memoria del tokenizer y vocabulario;
- margen de seguridad del proceso.

El motor debe rechazar una carga si la estimación excede el presupuesto configurado. Durante la ejecución debe monitorizar asignaciones y devolver `resource_limit` ante límites superados.

No confiar únicamente en el tamaño comprimido del archivo. No usar swap como sustituto de un límite de memoria. El tamaño del contexto debe estar acotado por modelo y por configuración.

En hardware limitado, la prueba inicial usará fixtures diminutos y tests de parser/tokenizer. No cargar modelos de varios GB en el equipo de desarrollo actual.

## 8. Seguridad y procedencia

- Modelos se instalan en un directorio dedicado, no ejecutable y con permisos restrictivos.
- Verificar SHA-256 y registrar origen/licencia/procedencia antes de habilitar un modelo.
- Rechazar symlinks inesperados, archivos especiales y cambios concurrentes durante la validación.
- Abrir archivos de forma segura y validar identidad del archivo antes y después de la lectura cuando corresponda.
- No ejecutar plugins, scripts, macros ni código nativo desde el modelo.
- No aceptar configuración de backend arbitraria desde el archivo de modelo.
- El servidor no debe tener permisos para modificar el sistema operativo ni los repositorios.
- Los diagnósticos no deben revelar prompts, credenciales, rutas privadas ni contenido de memoria.

## 9. Integración con el ecosistema

Flujo objetivo:

1. Assistant UI solicita una respuesta al ALPHA AGENT.
2. Agent valida sesión, permisos, contexto y política.
3. Model Router selecciona un modelo registrado.
4. Agent/Router envía una solicitud autenticada al ALPHA MODEL ENGINE.
5. Engine valida modelo, presupuesto y parámetros.
6. CPU/GPU backend genera tokens y devuelve resultado o error.
7. Agent incorpora la respuesta al flujo conversacional y solicita a MEMORY persistencia conforme a sus políticas.

El Engine no accede directamente a ALPHA MEMORY ni decide qué recuerdos se incorporan. Tampoco ejecuta herramientas o acciones del Agent.

La integración inicial debe conservar el puerto reservado `8766` solo si el contrato de servicio y autenticación lo valida. No iniciar un servidor falso ni marcar readiness de inferencia cuando solo responde health.

## 10. Pruebas de aceptación

### Parser y archivos
- fixtures GGUF válidos y versiones no soportadas;
- magic incorrecto, truncamiento, offsets inválidos, overflow, dimensiones absurdas;
- metadatos duplicados o mal tipados;
- tensores solapados, fuera de rango o desalineados;
- tipos de tensor no soportados;
- modificación concurrente y hash incorrecto.

### Tokenizer
- encode/decode de fixtures conocidos;
- tokens especiales, BOS/EOS y vocabulario;
- secuencias vacías, largas, Unicode y bytes inválidos;
- igualdad exacta con fixtures de referencia.

### Inferencia
- logits y generación contra fixtures numéricos de referencia;
- greedy determinista;
- temperature/top-k/top-p con parámetros válidos e inválidos;
- EOS, límite de tokens y contexto lleno;
- KV cache acotada;
- cancelación y timeout;
- concurrencia y backpressure.

### Servicio y seguridad
- loopback/socket solamente;
- autenticación requerida;
- límites de cuerpo y respuestas;
- modelo desconocido o no aprobado;
- no registrar contenido;
- proceso sin privilegios;
- ningún acceso de red externa;
- reinicio limpio y recuperación de errores.

Los tests unitarios no acreditan compatibilidad con un modelo real. La aceptación requiere un modelo de prueba cuya licencia y procedencia estén documentadas y una comparación numérica reproducible.

## 11. Estados verificables

Cada capacidad se registrará como una de:
- `designed`: contrato definido.
- `implemented`: código escrito.
- `tested_unit`: pruebas unitarias pasadas.
- `tested_reference`: comparación contra fixtures/referencia pasada.
- `tested_model`: modelo real compatible probado.
- `integrated`: conectado a Agent/Router.
- `operational`: servicio ejecutándose y validado en hardware declarado.

No usar “soportado” para una arquitectura o cuantización que solo aparece en documentación.

## 12. Secuencia de trabajo

**M0 — Revisión del workspace:** inventariar crates Rust y contratos existentes; fijar MSRV, licencias y estrategia offline.  
**M1 — Parser GGUF:** implementar lectura segura, límites, fixtures y fuzzing sin cargar modelos.  
**M2 — Tokenizer:** implementar una familia y validar fixtures exactos.  
**M3 — Tensor CPU:** operaciones base con pruebas numéricas y límites.  
**M4 — Primera arquitectura:** forward pass y logits para un fixture pequeño.  
**M5 — Generación:** sampler, KV cache, cancelación y memoria acotada.  
**M6 — API local:** health, models, chat completions, autenticación y límites.  
**M7 — Integración:** Agent/Router y pruebas end-to-end.  
**M8 — Aceleración:** CUDA/Vulkan solo después de backend CPU estable.

Cada hito requiere evidencia antes de avanzar. No ejecutar CI pesado ni compilar en el equipo actual sin una estimación de recursos y autorización.

## 13. Estado actual y límites

- No hay evidencia de un motor de inferencia propio implementado en los repositorios inspeccionados.
- El adaptador HTTP existente es un cliente de un servidor de modelos; no ejecuta inferencia.
- `127.0.0.1:8766` es una reserva de integración, no un servicio operativo.
- No se ha demostrado compatibilidad con GGUF, tokenizer, arquitectura Transformer ni cuantización.
- No hay backend CPU/GPU propio validado.
- Este documento define el contrato v0.1 y no habilita el servicio ni cambia la ISO.
- No se modifican `main`, no se abre PR, no se integra en producción y no se reconstruye la ISO en esta etapa.

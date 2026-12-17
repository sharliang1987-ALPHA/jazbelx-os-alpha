# Contrato del transporte HTTPS nativo de ALPHA

**Estado: especificación; no existe backend operativo.** El coordinador Python no debe considerarse una implementación de transporte ni una frontera de seguridad.

## 1. Responsabilidad

El backend implementa `PinnedHttpsTransport.request(url, destination, connect_timeout, read_timeout)`. Solo puede ser creado por el adaptador de adquisición de ALPHA después de validar configuración, binario y permisos. No se acepta un transporte elegido por contenido remoto, usuario no privilegiado ni variables de entorno.

## 2. Conexión fijada

1. Recibe `ApprovedDestination(hostname, port, addresses)` producido por la política de red.
2. Selecciona exclusivamente una IP de `addresses` y conecta directamente a esa IP. No usa DNS adicional, proxy HTTP(S), variables `*_PROXY`, PAC ni configuración heredada.
3. Usa el hostname original para SNI, validación estricta del certificado y cabecera HTTP Host. Nunca desactiva validación TLS.
4. Solo puerto 443 y HTTPS. No permite downgrade, credenciales, URL con usuario/contraseña ni esquemas alternativos.
5. Debe imponer connect timeout, read timeout, límite de cabeceras y límite de respuesta. Los timeouts son límites duros, no sugerencias.
6. No sigue redirecciones. Devuelve una ubicación al coordinador, que vuelve a validar URL, allowlist y DNS antes de otro intento.

## 3. Respuesta y ciclo de vida

- Respuesta de éxito final: HTTP 200 solamente.
- El cuerpo se entrega como stream binario y se cierra siempre, también ante cancelación, error o exceso de tamaño.
- No descomprime automáticamente gzip/br/deflate. Si se habilita compresión en el futuro, el límite debe aplicarse al tamaño descomprimido y comprimido.
- Rechaza respuestas ambiguas o malformadas, framing HTTP inválido, longitud contradictoria y encabezados duplicados conflictivos.
- No persiste cookies, autenticación, tokens ni credenciales Git.
- No registra cuerpos, secretos ni URLs con credenciales.

## 4. DNS, SSRF y redirecciones

- La lista de hosts autorizados procede de configuración administrada por ALPHA, no de la URL remota.
- Toda resolución debe rechazar el conjunto completo si contiene una IP no pública.
- Cada salto repite validación de URL y resolución. La conexión de ese salto usa una IP de esa resolución sin resolver otra vez.
- No se permiten redirects a hosts no aprobados, puertos distintos de 443, IP literales ni HTTP.
- Los endpoints LFS y submódulos requieren su propia validación y política; no heredan confianza automáticamente del repositorio padre.

## 5. Staging y publicación

- La raíz de staging la crea el instalador/administrador de ALPHA; el downloader no la crea.
- Debe ser absoluta, directorio real sin symlinks en la ruta, propiedad root o usuario de servicio y no escribible por grupo/otros.
- Crear archivo temporal exclusivo con modo 0600 dentro de staging.
- Aplicar límite de bytes al stream, calcular SHA-256, sincronizar el archivo y publicar sin reemplazo atómico.
- Rechazar colisiones; nunca sobrescribir un objeto existente.
- El proceso de promoción al almacén de adquisición es una operación separada, transaccional y auditada.

## 6. Integración y prohibiciones

- El transporte no ejecuta Git, hooks, filtros, LFS, submódulos ni código adquirido.
- Git se invocará después, mediante el adaptador de procesos y el runtime nativo compartido de ALPHA.
- No Docker, no servicio autónomo y no segundo sandbox.
- No activar red en ISO hasta que el backend pase pruebas de TLS, pinning IPv4/IPv6, DNS rebinding, redirects, proxies, timeout, truncamiento, framing HTTP, límites y limpieza tras SIGKILL.
- Mocks prueban la lógica del coordinador, pero no prueban pinning real, TLS ni aislamiento.

## 7. Estado actual

Implementados: política de URL/DNS, coordinador fail-closed, staging temporal, límite de bytes, hash, validación de longitud y publicación sin reemplazo.

Pendientes: backend HTTPS real, verificación TLS/SNI, conexión directa a IP aprobada, control del framing HTTP en socket real, pruebas de red adversariales, integración con runtime nativo, almacenamiento/provenance y activación en ISO.

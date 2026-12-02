# Integración ALPHA ↔ JAZBELX CLOUD

**Estado:** contrato documental; no implementado ni probado.  
**Contrato fuente de verdad:** [JAZBELX CLOUD — Contrato de integración Alpha ↔ Cloud v1](https://github.com/jazbelx-cloud/cloud-platform/blob/main/docs/arquitectura/contrato-integracion-alpha-v1.md)

## Responsabilidad de cada componente

- **ALPHA DESKTOP / ALPHA ASSISTANT:** interfaz, sesión local, memoria cifrada, herramientas y aprobaciones.
- **Cloud Adapter:** único adaptador de Alpha hacia Cloud Control API. No debe haber llamadas Cloud dispersas por la UI o por el agente.
- **Permission Broker:** autoriza cada operación según usuario, herramienta, recurso y entorno.
- **JAZBELX CLOUD:** catálogo y administración del plano de control; valida autenticación, RBAC, alcance y auditoría en el servidor.
- **ALPHA MOBILE:** se empareja con Alpha; no recibe credenciales ni tokens de Cloud.

## Límite de v1

Cloud v1 administra proyectos, entornos, aprovisionamiento y auditoría. Todavía no ofrece un plano de datos tipo Supabase para las aplicaciones. Alpha no debe tratarlo como base de datos de memoria, Auth de usuarios finales, Storage, Realtime ni Functions hasta que esos módulos tengan contratos y pruebas propios.

## Reglas obligatorias

1. API Cloud canónica: `/api/v1`, según el contrato HTTP detallado y ADR 0003.
2. No incluir tokens, contraseñas, connection strings ni secretos en prompts, historial, logs, notificaciones, ISO o repositorio.
3. No conectar bases de productos existentes ni cambiar sus variables, URLs, secretos o despliegues.
4. Las operaciones de creación/aprovisionamiento requieren aprobación específica en Permission Broker.
5. No permitir que el modelo ejecute operaciones administrativas directamente.
6. Cloud no disponible no debe impedir el funcionamiento local de Alpha.
7. La integración permanece detrás de una bandera desactivada hasta implementar y superar las pruebas de seguridad y contrato.

## Endpoints previstos

Consultar el contrato fuente de verdad para rutas completas. Alpha utilizará únicamente health, identidad, catálogo de proyectos, entornos, metadatos de bases y auditoría. Creación y aprovisionamiento quedan sujetos a aprobación explícita. La retirada/eliminación de bases está bloqueada para Alpha v1.

## Estado verificable

- [x] Contrato documental creado y enlazado.
- [ ] Cloud Control API implementada.
- [ ] Keycloak y RBAC probados.
- [ ] Cloud Adapter implementado.
- [ ] Permission Broker conectado al adaptador.
- [ ] Pruebas de contrato, aislamiento, revocación y modo offline aprobadas.
- [ ] Integración habilitada con datos de prueba autorizados.

No declarar conectividad ni sincronización hasta que las casillas pendientes tengan evidencia reproducible.

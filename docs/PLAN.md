# Plan del Proyecto — ERP para Clínica Odontológica (LUNA-IA)

> Fuente de verdad del proyecto. Cualquier modelo/agente que trabaje en este repositorio debe leer este archivo antes de tomar decisiones.

## 1. Objetivo y contexto

- **Proyecto académico** (Sistemas Abiertos II) con **intención comercial**: dejar el sistema bien estructurado para venderlo a un cliente potencial de clínica odontológica.
- **Fecha de entrega:** 05 de diciembre.
- **Equipo:** 3 personas; el trabajo principal lo realiza una sola persona.
- **Entregables académicos:** informe final, diagramas (arquitectura, ER, casos de uso, secuencia), manual técnico y manual de usuario.
- **Requisitos obligatorios del alcance:** agente de IA en WhatsApp y asistente de IA dentro del ERP.

## 2. Resumen funcional

Sistema ERP para una clínica odontológica con **3 sedes** que permite:

- Gestión de agenda/citas (crear, reprogramar, cancelar), pacientes, doctores, servicios/tratamientos, inventario y demás módulos (ver §7).
- **Agente de WhatsApp** que agenda, modifica y cancela citas conversando con el paciente (incluye entender **notas de voz**).
- **Asistente de IA interno** que responde preguntas ("¿cuántas citas hay hoy?", "¿cuántos pacientes se atendieron este mes?") y genera **gráficas** con endpoints analíticos predefinidos.
- Login restringido al personal de la clínica (sin registro público), con roles y 2FA.

## 3. Arquitectura

```
Paciente ─► WhatsApp ─► Evolution/Cloud API ─webhook─► Django (api_agente)
                                                        ├─► Celery (cola audio) ─► Whisper (audio → texto)
                                                        ├─► LLM (Ollama dev / API prod) ─tools─► API Django (mismo proceso)
                                                        └─► Evolution API (respuesta al paciente)
n8n ─► solo recordatorios (pacientes, doctores, asistentes) ─► Evolution/Cloud API
Personal ─► (cloudflared opcional) ─► reverse proxy ─► [React + /api] ─► Django
                                                                        ├─► PostgreSQL
                                                                        ├─► Redis
                                                                        └─► MinIO
```

> **Decisión de integración (03/11/2026):** el flujo del agente es **Evolution → Django → LLM**. n8n no interviene en la ruta de mensajes entrantes; solo ejecuta recordatorios programados. Los audios se descargan y transcriben en Django/Celery (no en n8n) para evitar saltos y copias de los archivos.

- **Dev/local:** todo en una máquina (16 GB) + Ollama en GPU + Whisper local.
- **Producción (venta):** VPS con reverse proxy (Caddy/TLS). El LLM va por **API en la nube**; Ollama no se usa en producción.
- **Ollama y Whisper** se ejecutan en el host (fuera de Docker), con la GPU. En producción se reemplazan por APIs.

## 4. Stack tecnológico

| Capa | Tecnología |
|---|---|
| Backend | Django 5 + Django REST Framework + `drf-spectacular` (OpenAPI) |
| Base de datos | PostgreSQL 16 (imagen `postgres:16`; `pgvector` **no** instalado todavía, reservado para futuro RAG) |
| Caché / colas | Redis + Celery (recordatorios, llamadas al LLM) |
| Archivos | MinIO (radiografías, fotos, documentos) vía `django-storages` |
| Frontend | React + Vite + TypeScript + **Ant Design 5** (`@ant-design/icons`, `@ant-design/charts`) |
| Estado/datos front | TanStack Query + React Router |
| LLM | Cliente **agnóstico** compatible-OpenAI (`httpx`): Ollama en dev, API en prod |
| Audio (STT) | **faster-whisper** local (`small`/`base`, `language=es`) |
| Automatización | n8n (solo recordatorios; el agente no pasa por n8n) |
| WhatsApp | Evolution API (Baileys) en dev/demo → Meta Cloud API en producción |
| Proxy/TLS | Caddy (producción); cloudflared opcional para demo local |
| Contenedores | Docker + docker-compose (perfiles `dev` y `prod`) |
| Servidor | Rocky Linux 9 |

## 5. IA

### 5.1 LLM agnóstico al proveedor (regla clave)
Se configura **solo por variables de entorno** — cambiar de proveedor no requiere tocar código:

```
LLM_PROVIDER=ollama|openai|groq|... 
LLM_BASE_URL=http://<host>:11434/v1     # dev: Ollama; prod: API en la nube
LLM_API_KEY=                            # vacío en dev local
LLM_MODEL=llama3.1:8b                   # dev; en prod el modelo de la API
```

- **Dev:** Ollama + `llama3.1:8b` (respaldos: `qwen3:4b`, `qwen3:8b`).
- **Prod/cliente:** modelo en la nube vía API (VPS pagado por membresía).
- **Decisión 06/11/2026 — modelo de dev:** se usa `llama3.1:8b`. Los modelos `qwen3` "razonan" y gastan cientos o miles de tokens internos aunque se les envíe `/no_think`; medido en la GTX 1060 (6 GB): `qwen3:4b` tarda 35–43 s por respuesta y sufre timeouts, `llama3.1:8b` responde en 2–3 s y no inventa acciones. `qwen3` quedó como alternativa si se dispone de más VRAM.

### 5.2 Agente de WhatsApp (Django)
- Orquestación en `api_agente`: el webhook de Evolution llama a Django, que encola el procesamiento en Celery, ejecuta el LLM con tools y responde por Evolution API.
- **Decisión 05/11/2026 — el agente corre en el mismo proceso Django.** Las tools usan serializers y modelos directamente (nunca SQL libre ni escritura sin validar); no hacen llamadas HTTP. El modelo `TokenServicio` queda solo para consumidores externos de `/api/agente/`, no para el flujo interno.
- **Tools implementadas (09/11/2026):** `listar_sedes`, `consultar_disponibilidad`, `consultar_mis_pacientes`, `listar_mis_citas`, `seleccionar_paciente`, `preparar_paciente`, `preparar_cita`, `preparar_cancelacion_cita`, `preparar_modificacion_cita`, `confirmar_accion`, `cancelar_accion`, `consultar_tratamientos`, `solicitar_revision_administrador`.
- **Cancelar y modificar citas (09/11/2026):** el agente solo opera sobre citas futuras del paciente que escribe (`_cita_del_paciente`). Igual que al crear, `preparar_*` deja un borrador y `confirmar_accion` exige una afirmación explícita del paciente. La cancelación cambia el estado a `cancelada` y la modificación reutiliza `AtencionSerializer` (valida sede, doctor, horario y choques).
- **Flujo de tratamiento:** al pedir una cita, el agente pregunta primero qué tratamiento necesita, consulta el catálogo con `consultar_tratamientos` y da el precio de referencia. Si no existe, no agenda: informa que no está disponible y llama a `solicitar_revision_administrador`, que avisa al administrador. El tratamiento se recuerda durante toda la conversación: `preparar_cita` lo valida contra todos los mensajes del paciente, no solo los últimos 3, para que no se pierda mientras se elige sede, día y hora.
- **Consultar/confirmar una cita (09/11/2026):** si el paciente pide los datos de su cita o no recuerda la fecha, `listar_mis_citas` los devuelve. Si el número tiene **un solo paciente registrado**, la tool lo selecciona automáticamente (antes exigía `seleccionar_paciente` y el agente podía quedarse sin responder).
- **Números del administrador (09/11/2026):** los avisos enviados a `ADMIN_WHATSAPP` se guardan con rol `SISTEMA`, así su eco no pausa el hilo. Esos números son de uso humano: **si el administrador escribe, el agente se pausa** y solo se reactiva manualmente desde el admin. Se avisa al crear, modificar y cancelar una cita (y cuando falta un tratamiento). La fecha se envía con el día de la semana, por ejemplo `lunes 16/11/2026 a las 08:30`.
- **Confirmaciones simples (09/11/2026):** si el último mensaje del paciente es una afirmación corta (`si`, `sí`, `sip`, `claro`, `correcto`, `confirmo`, `ok`, `dale`, `de acuerdo`, `está bien`, `perfecto`, con o sin tilde), `agente.responder` ejecuta `confirmar_accion` en código, sin pasar por el modelo. Así un "si" sin acento no se interpreta como ambiguo ni el agente vuelve a preguntar.
- **Crear o agendar es en dos pasos:** `preparar_*` guarda un borrador en `ConversacionWhatsApp.borrador`; `confirmar_accion` solo actúa si el último mensaje del paciente es afirmativo (se valida en código con una expresión regular, no en el prompt).
- **Todas las sedes:** el token de servicio puede consultar y agendar en cualquiera de las 3 sedes. La sede es argumento obligatorio; si el paciente no la menciona, el agente la pregunta antes de agendar.
- **Un solo número de WhatsApp** para las 3 sedes. El paciente se identifica por el teléfono del remitente; el LLM **nunca** elige el `paciente_id`: lo toma la capa de tools desde la conversación.
- **Confirmación explícita** antes de crear, modificar o cancelar citas y pacientes. El estado se guarda en Django, no en el prompt.
- **Reglas de negocio y permisos viven en Django**, no en el prompt.
- **Creación de pacientes por WhatsApp (06/11/2026):**
  - Obligatorios: nombres, apellidos, fecha de nacimiento y sede. El teléfono lo aporta la conversación.
  - **Un mismo número puede tener varios pacientes (familiares).** `preparar_paciente` ya no bloquea el alta si el número ya tiene un paciente; se rechazan duplicados por DNI o por nombre+fecha. Para agendar a un familiar hay que confirmar primero su alta.
  - **DNI (identidad):** obligatorio para mayores de 18 años; opcional para menores, que se registran a nombre de un tutor. Se normaliza a 13 dígitos y es único cuando existe. Se valida un formato básico (departamento 01-18, no todo ceros). El año del DNI **no** se compara con la fecha de nacimiento: puede corresponder al trámite, por ejemplo un cambio de nombre hecho años después de nacer.
  - La **edad no se guarda**: se calcula desde la fecha de nacimiento y se muestra en el resumen de confirmación.
  - La dirección es opcional: si falta, se usa la de la sede donde quiere ser atendido.
  - Los datos pueden llegar en **uno o varios mensajes**. `preparar_paciente` mezcla lo nuevo con lo ya guardado y devuelve `faltan` con lo que queda por pedir; el agente solo pregunta eso.
  - Recomendados (se preguntan, no bloquean): sexo, correo.
  - Antes de crear, buscar por teléfono e identidad. Si el teléfono ya existe, no se duplica: se pregunta para quién es la cita o se deriva a recepción.
  - El agente informa el tratamiento de datos y registra la aceptación.
- **Alcance de la conversación:** el agente solo responde sobre citas, sedes, horarios y los datos de la cita de quien escribe. Rechaza temas ajenos (usuarios, contraseñas, administración, otras personas) y nunca revela ids internos, totales ni listados de la base de datos.
- **Contexto y ejemplos (few-shot):** `api_agente/contexto.py` contiene pares mensaje del paciente / respuesta esperada que se añaden al prompt en cada llamada. Se editan sin tocar la lógica y no se guardan en la BD.
- **Tabla de conversaciones:** `ConversacionWhatsApp` y `MensajeWhatsApp` en PostgreSQL, con contenido cifrado y retención configurable (por defecto 90 días).
- **Atención humana por hilo (06/11/2026):** `ConversacionWhatsApp.agente_activo`. Si una persona escribe desde el WhatsApp de la clínica, el hilo se pausa solo; las respuestas del propio agente se reconocen por `wa_message_id` y no lo pausan. Desde el admin se puede pausar/reactivar. Con el hilo pausado, los mensajes del paciente se guardan pero el agente no responde.
- **Mensajes viejos al reiniciar (23/11/2026):** Evolution entrega al reconectar los mensajes acumulados mientras el proyecto estaba apagado. `api_agente/vigencia.py` los descarta antes de guardarlos/encolarlos si superan `WHATSAPP_MENSAJE_MAX_ANTIGUEDAD_SEGUNDOS` (300 s por defecto) o si su marca de tiempo es anterior al arranque del proceso (`WHATSAPP_ARRANQUE_TOLERANCIA_SEGUNDOS`, 90 s). Las tareas de Celery que quedaron en el broker al apagar también se omiten al ejecutarse si el mensaje ya es viejo. Así el agente solo responde conversaciones activas, no hilos que quedaron pendientes de una sesión anterior.

### 5.3 Audio (notas de voz)
Flujo: webhook de Evolution → tarea Celery en cola `audio` → descarga del audio (base64, en memoria) → **faster-whisper** (`language="es"`, `vad_filter=True`) → texto → entra al agente como mensaje normal.
- El modelo se carga una vez por proceso worker. Concurrencia 1 en la cola `audio`.
- Dedupe por `messageId` de WhatsApp.
- El audio no se guarda en disco ni en BD; solo el texto transcrito.
- Fallback: si la transcripción falla, pedir al paciente que escriba.

### 5.4 Asistente interno del ERP
- Endpoints analíticos predefinidos (`/api/analitica/...`: citas-hoy, atendidos-mes, por-servicio, por-hora, por-sede, ingresos).
- El LLM **elige la tool** e interpreta la pregunta; el backend devuelve `{tipo_grafica, ejes, datos}`.
- Herramienta de **análisis estratégico** (`analisis_estrategico`): tendencias por mes, proyección del próximo mes, tratamientos más solicitados, horas pico, carga de doctores, sedes, lista de espera e ingresos. Los cálculos los hace el backend; el modelo solo interpreta y propone el plan.
- El frontend renderiza con Ant Design Charts. **No se usa SQL libre.**

## 6. Autenticación, roles y seguridad

- **Sin registro público.** El admin **invita por correo**; el receptor **acepta**, verifica su email y **crea su contraseña**.
- **2FA: TOTP + códigos de recuperación** (Google/Microsoft Authenticator). Obligatorio para roles `admin` y `doctor`. Sin passkeys por ahora. Sin confirmación de dispositivo nuevo por ahora (si hay tiempo, se añade).
- **RBAC** por rol (`admin`, `doctor`, `recepcionista`, `asistente`) **y por sede** (querysets filtrados por las sedes del usuario; el admin ve consolidado). Además, historia clínica y odontograma exigen que el doctor esté activo y tenga asignada la sede del registro; si no, la API responde 400 en el campo `doctor`.
- **Sesiones y cookies (23/11/2026):** cookie de sesión `HttpOnly` y `SameSite=Lax`; la de CSRF queda legible por el frontend (`CSRF_COOKIE_HTTPONLY=False`) porque `cliente.ts` la copia al encabezado `X-CSRFToken`. En producción (`DEBUG=False`) se activan solas `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_SSL_REDIRECT` y HSTS (1 año); todo se puede ajustar por entorno. La sesión expira por inactividad a las 8 h (`SESSION_SAVE_EVERY_REQUEST=True`, `SESSION_COOKIE_AGE_SEGUNDOS=28800`). Detrás de Caddy/nginx se respeta `X-Forwarded-Proto`. `X-Frame-Options=DENY`, `nosniff` y `Referrer-Policy=same-origin`.
- **Bloqueo por intentos (23/11/2026):** `django-axes` con 5 fallos, 15 min de espera y reinicio del contador al entrar bien. El bloqueo es por **combinación usuario+IP** (`AXES_LOCKOUT_PARAMETERS = [["ip_address", "username"]]`), así un empleado que se equivoca no bloquea a toda la clínica. El login responde `429` con `Retry-After` y no revela si la contraseña era correcta. Los tests limpian los intentos de la caché Redis entre casos.
- Librerías: `django-allauth[mfa]` + `django-axes` (bloqueo por intentos) + modelo `Invitacion` propio.
- **Auditoría:** `django-simple-history` en modelos clínicos + registro de accesos/cambios.
- **Agente n8n:** no usa sesión de usuario; se autentica con **token de servicio** con permisos acotados.
- **Correo:** Mailpit en dev (solo captura). El backend usa SMTP configurable por entorno (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`/`EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_TIMEOUT`): sirve Gmail con contraseña de aplicación para probar con correos reales y cualquier proveedor transaccional en producción (se decide al vender). Si el envío falla, la invitación se borra y la API devuelve 400 (no se miente al admin). `manage.py probar_correo <destino>` verifica el SMTP. El enlace de invitación usa `FRONTEND_URL`, que debe ser accesible desde el dispositivo del destinatario (en demo, URL de ngrok/cloudflared).
- Infra: Postgres/Redis/Ollama sin puertos públicos; TLS por proxy; backups `pg_dump` + WAL a MinIO.
- Datos clínicos = sensibles → mínimo privilegio, cifrado, auditoría y backups.

## 7. Módulos (alcance completo)

1. Dashboard por rol
2. Agenda / Citas (+ lista de espera)
3. Pacientes / Historia clínica
4. Odontograma
5. Doctores (+ comisiones)
6. Servicios / Tratamientos / Planes de tratamiento
7. Inventario (por sede) + Proveedores + Órdenes de compra
8. Laboratorio (trabajos externos)
9. Caja / Pagos (**sin facturación**)
10. Documentos (MinIO: radiografías, fotos, consentimientos)
11. Recordatorios automáticos (WhatsApp)
12. Asistente IA
13. Usuarios / Roles / Sedes
14. Auditoría
15. Configuración (horarios, feriados por sede)
16. Suscripción SaaS (cobro a la clínica)

> **No se incluye facturación a pacientes.** La suscripción del SaaS (módulo 16) sí se cobra con tarjeta mediante una pasarela *merchant of record* (Paddle); eso no es facturación fiscal hondureña ni genera comprobantes de la clínica a sus pacientes.

## 8. Modelo de datos (núcleo, multi-sede)

- `Organizacion` (capa superior, preparada para multi-tenant futuro; hoy una sola)
- `Sede` (nombre, dirección, horarios, feriados)
- `Usuario` (rol + M2M sedes)
- `Doctor` (especialidades, M2M sedes, horario por sede)
- `Paciente` (global, sede de origen, dirección obligatoria: si no se conoce, la de la sede donde se atiende), `HistoriaClinica`, `Odontograma`
- `Servicio` → `Tratamiento` → `PlanTratamiento`
- `Atencion` (sede, doctor, paciente, tipo de trabajo, estado: pendiente/confirmada/completada/cancelada), `ListaEspera`
- `Insumo`, `Stock` (por sede), `MovimientoStock`, `Proveedor`, `OrdenCompra`
- `Pago`/`Abono`, `Comision`
- `Documento`, `Consentimiento`
- `ConversacionWhatsApp`, `AuditLog`
- `Plan`, `Suscripcion`, `FacturaSuscripcion`, `EventoPasarela` (cobro del SaaS)

> **Decisión de agenda (24/10/2026):** `Atencion` unifica cita y visita. Una cita futura nace `pendiente`, puede pasar a `confirmada`, y al realizarse pasa a `completada`; `cancelada` queda para citas anuladas.
>
> - No se puede marcar como `completada` una cita con fecha futura.
> - El honorario del doctor se registra al completar la atención; puede ser 0 si el doctor es interno o no genera comisión. En citas pendientes o confirmadas también puede quedar en 0.
> - Los montos de honorarios y precios de tipos de trabajo tienen un tope de **L 500,000.00**, validado en frontend y backend.
> - El dashboard cuenta “Citas pendientes (7 días)” desde mañana y solo incluye estados `pendiente` y `confirmada`.
> - La tabla “Citas y atenciones de hoy” muestra todos los estados del día para dar contexto operativo.

## 9. Localización

- País: **Honduras** · Idioma: **español**
- Zona horaria: `America/Tegucigalpa`
- Moneda: **Lempira (HNL)**
- Teléfono: prefijo **+504**

## 10. Infraestructura y despliegue

- **Compose con perfiles:** `docker-compose.dev.yml` y `docker-compose.prod.yml`.
- Servicios: `postgres`, `redis`, `backend`, `frontend`, `n8n`, `evolution-api`, `minio` (+ `caddy` en prod; `cloudflared` opcional; `portainer`/`uptime-kuma` en prod).
- **Ollama y Whisper fuera de Docker** (host con GPU) en dev.
- **Producción:** VPS con dominio + Caddy (TLS). LLM por API. Cloudflared solo para demo local o Cloudflare Access.
- Backups automáticos de PostgreSQL; monitoreo con Uptime Kuma.

## 11. Cronograma (7 semanas: 15 oct → 5 dic)

| Semana | Trabajo | Documentación en paralelo |
|---|---|---|
| S1 (15–21 oct) | Infra: compose dev/prod, Rocky, Ollama, esqueleto Django/React, login Ant Design | Arquitectura C4 + ER inicial |
| S2 (22–28 oct) | Auth + roles + sedes + CRUD Pacientes/Doctores/Servicios | Casos de uso + modelo de datos |
| S3 (29 oct–4 nov) | Agenda/Citas + disponibilidad + dashboard por rol | ER final + manual técnico (instalación) |
| S4 (5–11 nov) | Endpoints analítica + Asistente IA (tool LLM + gráficas) | Secuencia del asistente |
| S5 (12–18 nov) | Agente WhatsApp (n8n + Evolution + tools) + audio (Whisper) | Secuencia del agente |
| S6 (19–25 nov) | Historia clínica + Odontograma + inventario + endurecimiento de seguridad | Manual de usuario + informe (borrador) |
| S7 (26 nov–5 dic) | Pruebas, correcciones, demo, ensayo | Informe final + revisión + capturas |

**Hitos:** fin S3 = ERP navegable · fin S5 = agente + asistente funcionando (crítico) · S7 = todo entregado.
**Red de seguridad:** si el tiempo aprieta, se posponen módulos "deseables" (inventario, caja, laboratorio), **nunca** el agente ni el asistente.

## 12. Supuestos

- Despliegue **single-tenant** (un VPS por cliente), con el **esquema preparado** para multi-tenant.
- Documentación en **español** (ajustar a formato/APA de la universidad si se exige).
- Máquina de desarrollo a **16 GB de RAM** con GPU GTX 1060 (6 GB VRAM) para Ollama/Whisper.

## 13. Notas de riesgo

- **Hardware:** la GPU está en la máquina de desarrollo (no siempre encendida). Para la demo basta con que esté encendida; para el cliente, usar host 24/7 o API.
- **Alcance vs. tiempo:** son muchos módulos para una persona en 7 semanas → congelar alcance al MVP y usar la red de seguridad.
- **Integración LLM/WhatsApp:** reservar S4–S5 con margen; mantener fallback a texto si el audio falla.
- **Documentación:** redactarla cada semana, no al final.

## 14. Estado operativo del entorno de desarrollo

> Actualizado: 24/10/2026. Esta sección conserva decisiones operativas que no deben perderse.
> Los valores reales de secretos viven solo en `backend/.env` (ignorado por Git).

### 14.1 Variables de entorno y secretos

- `backend/.env` es local y **nunca** se sube al repositorio. La plantilla versionada es `backend/.env.example`.
- Generar `DJANGO_SECRET_KEY`:
  `python -c "import secrets; print(secrets.token_urlsafe(64))"`
- Generar `TOTP_ENCRYPTION_KEY`:
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- `TOTP_ENCRYPTION_KEY` debe ser la misma en todas las máquinas que compartan una BD con 2FA ya configurado. Si no coincide, hay que borrar los dispositivos TOTP y configurarlos de nuevo.
- **No cambiar `TOTP_ENCRYPTION_KEY` con dispositivos 2FA ya registrados.** Los secretos TOTP se guardan cifrados con esa clave; al cambiarla, Django lanza `InvalidToken` y el código de Microsoft/Google Authenticator se rechaza aunque sea correcto. Pasó el 24/10/2026 al crear `backend/.env` después de configurar 2FA. Solución: mantener la clave anterior, re-cifrar los secretos con la nueva, o borrar `users_dispositivototp` y volver a configurar el 2FA.
- Los dumps de la BD incluyen los secretos TOTP cifrados: quien los importe debe usar la misma `TOTP_ENCRYPTION_KEY` o resetear el 2FA.
- `N8N_ENCRYPTION_KEY` vive en `infra/.env` (no versionado). n8n cifra con ella las credenciales guardadas; si se cambia, hay que volver a crear la credencial Header Auth del token de servicio. Generar con `openssl rand -hex 32`.
- El LLM se configura solo por variables de entorno (`LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`); no se hardcodea.
- Los secretos se comparten por canal privado (Drive/OneDrive/WhatsApp), nunca por GitHub.

### 14.2 Base de datos de desarrollo

- Motor: **PostgreSQL 16 en Docker** (`infra/docker-compose.dev.yml`). No se usa SQLite.
- Contenedor: `luna-ia-dev-postgres-1`
- Host/puerto: `127.0.0.1:5432`
- Base de datos: `luna_ia`
- Usuario: `luna`
- Contraseña: `luna_dev_pass`
- Volumen: `luna-ia-dev_pg_data` (dentro de Docker Desktop/WSL2, en `/var/lib/docker/volumes/luna-ia-dev_pg_data/_data`).
- Conectar por consola:
  `docker exec -it luna-ia-dev-postgres-1 psql -U luna -d luna_ia`
- Servicios de apoyo:
  - Redis: `127.0.0.1:6379` (sin contraseña en dev).
  - MinIO: `127.0.0.1:9000` (API) y `http://127.0.0.1:9001` (consola), usuario `minioadmin`, contraseña `minioadmin_dev`.
  - Mailpit: `127.0.0.1:1025` (SMTP) y `http://127.0.0.1:8025` (bandeja de prueba).
- Datos existentes al 24/10/2026: 2 sedes, 2 pacientes, 3 doctores, 2 especialidades, 2 tipos de trabajo, 4 atenciones (3 completadas y 1 pendiente) y 2 usuarios (1 superusuario y 1 admin). Las contraseñas están hasheadas y no se pueden leer.

### 14.3 Compartir datos con el equipo

Método recomendado: **exportar un dump SQL**, no copiar el volumen.

Exportar en la máquina de origen:

```powershell
New-Item -ItemType Directory -Force backups
docker exec luna-ia-dev-postgres-1 pg_dump -U luna -d luna_ia -Fc --no-owner --no-privileges -f /tmp/luna_ia.dump
docker cp luna-ia-dev-postgres-1:/tmp/luna_ia.dump .\backups\luna_ia.dump
```

El archivo `backups/luna_ia.dump` está ignorado por Git y se comparte por canal privado.
Importar en la máquina de destino:

```powershell
docker compose -f infra/docker-compose.dev.yml up -d
docker cp .\backups\luna_ia.dump luna-ia-dev-postgres-1:/tmp/luna_ia.dump
docker exec -it luna-ia-dev-postgres-1 pg_restore -U luna -d luna_ia --clean --if-exists --no-owner --no-privileges /tmp/luna_ia.dump
```

Después de importar, detener `runserver` y resetear credenciales de aplicación:

```powershell
docker exec -it luna-ia-dev-postgres-1 psql -U luna -d luna_ia -c "DELETE FROM users_dispositivotp; DELETE FROM users_codigorecuperacion;"
cd backend
python manage.py changepassword <usuario>
```

Alternativa (no recomendada): copiar el volumen completo `luna-ia-dev_pg_data` como `pg_data.tar.gz` con PostgreSQL detenido y la misma versión 16. Los comandos están en el `README.md`, sección “Compartir la base de datos de desarrollo”.

### 14.4 Repositorio y publicación

- Repositorio Git inicializado en la raíz del proyecto.
- `.gitignore` excluye `.env`, `.venv`, `node_modules`, `dist`, `backups/`, `media`, `staticfiles`, logs y archivos de editor/SO.
- `README.md` contiene requisitos, instalación paso a paso, variables de entorno, URLs y comandos para publicar en GitHub.
- Antes de cada `git add`, verificar que no se incluyan secretos ni datos de pacientes:

```powershell
git status --short
git check-ignore -v backend/.env backups/luna_ia.dump
git add --dry-run .
```

- Publicación inicial:

```powershell
git add .
git commit -m "chore: preparar repositorio para GitHub"
git branch -M main
git remote add origin <URL_DEL_REPOSITORIO>
git push -u origin main
```

## 15. Estado de implementación (avance real)

> Actualizado: 29/11/2026. Esta sección describe **qué existe ya en el código**, para que quien retome el proyecto no repita trabajo. Lo planificado está arriba; aquí va lo construido y lo que falta.

### 15.1 Puesta en marcha en desarrollo (Windows)

```powershell
# 1) Infra (PostgreSQL, Redis, Evolution API, MinIO, Mailpit)
docker compose -f infra/docker-compose.dev.yml up -d

# 2) Backend
cd backend
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver

# 3) Worker de Celery (otra terminal)
cd backend
.\.venv\Scripts\celery.exe -A config worker -Q default,audio --pool=solo -l info

# 4) LLM local (host, fuera de Docker)
ollama pull llama3.1:8b
```

- Evolution API: `http://127.0.0.1:8080` (manager en `/manager`, apikey en `infra/.env`). Imagen `evoapicloud/evolution-api:v2.3.7`: las versiones `v2.1.x`/`v2.2.x` de `atendai/evolution-api` ya no existen en Docker Hub o tienen un bucle de reconexión que impide generar el QR.
- La instancia de WhatsApp se llama `luna-ia` y su webhook apunta a `http://host.docker.internal:8000/api/agente/webhook/evolution/<secreto>/`. El webhook se configura con body anidado en `POST /webhook/set/luna-ia` (`{"webhook": {...}}`); con el body plano devuelve 400.
- `backend/.env` añade, además de lo de la sección 14.1: `MENSAJES_ENCRYPTION_KEY` (si falta se deriva de `DJANGO_SECRET_KEY`), `EVOLUTION_BASE_URL`, `EVOLUTION_API_KEY`, `EVOLUTION_INSTANCE`, `EVOLUTION_WEBHOOK_SECRET`, `LLM_TIMEOUT_SEGUNDOS=120`, `WHATSAPP_MENSAJE_MAX_ANTIGUEDAD_SEGUNDOS`/`WHATSAPP_ARRANQUE_TOLERANCIA_SEGUNDOS` (por defecto `300` y `90`) y `WHISPER_MODEL`/`WHISPER_DEVICE`/`WHISPER_COMPUTE_TYPE`/`WHISPER_LANGUAGE`/`WHISPER_BEAM_SIZE` (por defecto `small`, `auto`, `int8`, `es`, `5`).

### 15.2 Qué está implementado

- **Recordatorios automáticos de citas por WhatsApp (29/11/2026):**
  - Flujo: **n8n** ejecuta cada día a las 16:00 (Honduras) → `POST /api/agente/recordatorios/enviar/` en Django → Django arma el mensaje, envía por Evolution y registra el resultado → `POST /api/agente/recordatorios/resumen-admin/` envía al administrador el detalle de las citas del día siguiente. n8n **no** habla con Evolution ni atiende mensajes entrantes: solo dispara el horario (plan §3).
  - Modelo `api_agente.RecordatorioCita` (migración `api_agente.0005`): cita, fecha para la que se envió, teléfono, texto, estado (`pendiente`, `enviando`, `enviado`, `confirmado`, `no_asistira`, `reprogramar`, `error`), `wa_message_id`, intentos, último error y respuesta del paciente. Único por `atencion + fecha_cita`; si la cita se reprograma se crea uno nuevo para la nueva fecha.
  - Recordatorio al paciente **un día antes** (`RECORDATORIOS_DIAS_ANTICIPACION=1`): nombre, fecha con día de la semana, hora, tratamiento, doctor, sede y dirección, más las opciones `1. Sí, asistiré`, `2. No podré asistir`, `3. Quiero cambiar la fecha u hora`. Se manda como texto numerado porque es lo que funciona de forma estable con Baileys; `RECORDATORIOS_BOTONES=True` intenta además botones nativos (`sendButtons`) y si fallan reenvía el texto.
  - Respuesta del paciente: se interpreta **en código**, sin LLM. Reconoce los ids de botones (`confirmar:<id>`, `no_asistira:<id>`, `reprogramar:<id>`), `1/2/3`, "sí/sip/claro/confirmo", "no podré/no puedo/no asistiré" y "cambiar/reprogramar/otra fecha". `1` pasa la cita de `pendiente` a `confirmada` con `save()` para que quede en `simple-history`; `2` registra `no_asistira` y avisa al administrador, pero **no cancela la cita** (la clínica decide); `3` pide día y hora y deja que el agente continúe la reprogramación. Una respuesta repetida o un "3" después de "no podré" se atienden sin volver al modelo.
  - Los recordatorios también funcionan en hilos con `agente_activo=False`: la respuesta al recordatorio se guarda y se procesa (el flujo es transaccional), sin reactivar el agente ni alterar la pausa.
  - Idempotencia y eco: el envío se reclama de forma atómica (`enviando`), no se repite si ya está `enviado`/respondido, los errores se reintentan en la siguiente ejecución y el `wa_message_id` se guarda como mensaje `AGENTE` para reconocer el eco. Si el eco llega antes de guardarse, el webhook reconoce el texto por el marcador "Responda con una opción:" y no pausa el hilo.
  - Resumen al administrador: total de citas, confirmadas, por confirmar, no asistirán, ingreso estimado y detalle agrupado por sede con hora, paciente, tratamiento y doctor. Se envía a todos los números de `ADMIN_WHATSAPP`.
  - Endpoints con **token de servicio** (n8n): `GET /api/agente/recordatorios/pendientes/?fecha=AAAA-MM-DD`, `POST /api/agente/recordatorios/enviar/` y `POST /api/agente/recordatorios/resumen-admin/`. Endpoints del panel (sesión): `GET /api/agente/panel/recordatorios/?fecha=...` (admin y recepción, filtrado por sede), `POST .../panel/recordatorios/enviar/` (todos los pendientes) y `.../resumen/` (solo admin). Código: `api_agente/recordatorios.py` y `api_agente/recordatorios_views.py`.
  - **Envío individual (29/11/2026):** cada fila del panel tiene un botón **Enviar** para mandar solo esa cita (útil para citas recién creadas) y **Reenviar** si ya se había enviado. Endpoint `POST /api/agente/panel/recordatorios/<atencion_id>/enviar/` (solo admin); `forzar=true` reenvía un recordatorio en estado `enviado`, pero **nunca** uno que el paciente ya respondió (`confirmado`, `no_asistira` o `reprogramar`). El envío masivo se renombró a **Enviar a todos los pendientes** y sigue omitiendo los ya enviados o respondidos.
  - Frontend: nueva página **Recordatorios** (`frontend/src/paginas/Recordatorios.tsx`, API en `frontend/src/api/recordatorios.ts`) con selector de fecha (por defecto mañana), métricas, tabla de citas con estado y respuesta, y botones para enviar a mano los recordatorios o el resumen (solo admin). Entrada en el menú para admin y recepción.
  - n8n: servicio añadido a `infra/docker-compose.prod.yml` y `infra/docker-compose.dev.yml` (UI en `127.0.0.1:5678`, volumen `n8n_data`, `N8N_ENCRYPTION_KEY` en `infra/.env`). Workflow `infra/n8n/recordatorios-luna-ia.json`, importado y **activo** en producción como `LUNA-IA · Recordatorios de citas` (Schedule Trigger 16:00, dos nodos HTTP con credencial Header Auth `LUNA-IA · Token de servicio`). Token creado con `manage.py crear_token_agente n8n-recordatorios`.
  - Configuración: `RECORDATORIOS_WHATSAPP` (interruptor), `RECORDATORIOS_DIAS_ANTICIPACION` (1) y `RECORDATORIOS_BOTONES` (False). Documentado en `backend/.env.example`.
  - **Límite de producción:** con Evolution/Baileys el mensaje libre funciona; con **Meta Cloud API** un mensaje iniciado por la clínica fuera de la ventana de 24 h requiere una **plantilla aprobada** con botones de respuesta rápida. Para vender, hay que crear esa plantilla en Meta y cambiar el envío a `sendTemplate` (o mantener Evolution con un número dedicado). No se implementó todavía porque la demo usa Evolution.
  - Prueba realizada: resumen de administrador enviado con el token de n8n a través de Evolution (respuesta `enviados: 1`). La base de producción no tenía citas futuras al momento de la prueba, así que no se envió un recordatorio a un paciente real.
- **Menú lateral y adaptación a móvil (26/11/2026):** el menú lateral ya se cierra al tocar fuera de él. Cuando la pantalla mide menos de 992 px se muestra flotante sobre el contenido y se añadió una capa oscura (`fondo-menu`) que, al tocarla, lo cierra; además se cierra con `Escape`, al cambiar de ruta (aunque se navegue desde un botón o el historial) y se bloquea el scroll del fondo mientras está abierto. El estado inicial usa `window.matchMedia` para que en el móvil no aparezca abierto durante el primer render. Adaptación general: `.contenido` reduce su relleno (16 px en tablet, 12 px en móvil), las tarjetas usan 16 px de relleno en pantallas pequeñas, los filtros con ancho fijo (inputs, selects y date pickers) se limitan al ancho disponible y bajan de línea en lugar de salirse del margen, la paginación se envuelve y **todas las tablas** tienen `scroll={{ x: 'max-content' }}` para desplazarse en horizontal dentro de su tarjeta en vez de desbordar la pantalla. En el asistente IA, la burbuja con gráfica ya no impone `minWidth: 320`. Tras el cambio hay que reconstruir el frontend (`npm run build`) en producción.
- **ERP previo:** usuarios con 2FA, sedes, pacientes, agenda, servicios, tratamientos, inventario, pagos, documentos, analítica de consulta y auditoría. Dirección del paciente obligatoria en modelo y en BD (`CheckConstraint`).
- **Agenda por especialidad y doctores por sesión (25/11/2026):**
  - `servicios.TipoTrabajo` ahora tiene `especialidades` (M2M, migración `servicios.0004`). Si el tipo no tiene especialidades asignadas, no restringe (trabajo general); si tiene varias, el doctor necesita al menos una.
  - `AtencionSerializer` y `ListaEsperaSerializer` rechazan un doctor que no cubra la especialidad de los tipos elegidos. La regla vive en Django (`servicios.models.doctor_puede_realizar`), no en el prompt.
  - `GET /api/atenciones/disponibilidad/` acepta `tipos_trabajo` (ids separados por coma) y filtra los doctores por especialidad. Por defecto **no lista doctores `contratado` (por sesión)**; se pueden incluir con `incluir_contratados=1` o consultando un `doctor` explícito, y la respuesta marca `requiere_confirmacion`.
  - El formulario de tipos de trabajo permite asignar una o varias especialidades; la tabla las muestra. Al crear/editar una cita, lista espera o agendar una espera, el selector de doctor se filtra por las especialidades de los tipos elegidos y oculta los doctores por sesión tras un check "Mostrar doctores por sesión"; si se elige uno, se avisa que hay que confirmar su disponibilidad. En cita y agendar espera, el doctor queda deshabilitado hasta elegir el tipo de trabajo.
  - En producción Caddy sirve `frontend/dist`; tras cambiar el frontend hay que ejecutar `npm run build` en `frontend/` y recargar con Ctrl+Shift+R. El `dist` se reconstruyó el 25/11/2026 con estos cambios.
  - El agente de WhatsApp (`consultar_disponibilidad`, `preparar_cita` y modificación) solo ofrece/asigna doctores internos con la especialidad del tratamiento; `consultar_disponibilidad` acepta `tipo_trabajo_id`.
  - Si `preparar_cita` no encuentra doctor interno y el tratamiento solo lo realiza un doctor por sesión, **crea automáticamente la `SolicitudDisponibilidad`** y avisa al admin. Antes el LLM podía decir “voy a consultar” sin llamar a la herramienta; ahora la solicitud se crea en código y el mensaje al admin dice “Hay un paciente que quiere agendar una cita”.
  - **Pendiente operativo:** asignar especialidades a los tipos de trabajo existentes desde Configuración → Tipos de trabajo. Mientras estén vacíos, se comportan como trabajos generales y no filtran doctores.
  - **Despliegue:** `servicios.0004` aplicada el 25/11/2026 en el stack `infra/docker-compose.prod.yml` (el compose de desarrollo no tiene servicio `backend`: ese se ejecuta en el host). Tras el cambio se reconstruyeron y recrearon `backend` y `worker`.
- **Disponibilidad de doctores por sesión desde WhatsApp (25/11/2026):**
  - Nuevo modelo `api_agente.SolicitudDisponibilidad` (migración `api_agente.0003`) y nuevos estados de conversación `esperando_disponibilidad` / `esperando_horario`.
  - Cuando `consultar_disponibilidad` no encuentra doctores internos para el tratamiento pero sí un doctor `contratado`, devuelve `requiere_solicitud`. El agente llama `solicitar_disponibilidad_doctor_sesion`, avisa al administrador (`ADMIN_WHATSAPP`) con paciente, teléfono, sede, tratamiento, doctor y fecha deseada, y le pide los horarios por audio o texto.
  - El webhook deja de ignorar al administrador cuando hay una solicitud activa: guarda su mensaje y lo procesa con la tarea `procesar_admin`. Si es audio, lo transcribe con Whisper.
  - Los horarios se extraen con el LLM (respaldo por regex para fecha/hora explícitas) y **siempre** se confirman antes de usarlos: el agente responde al admin con `Escuché: "..."`, la lista interpretada y `¿Son correctos?`. Solo con un “sí” se envían al paciente.
  - El paciente recibe una lista numerada de opciones y elige una; la herramienta `seleccionar_horario_sesion` crea la cita con las validaciones normales de `AtencionSerializer` y avisa al admin. El administrador puede responder `#<id>` para referirse a una solicitud concreta; si hay varias, se usa la más reciente.
  - Límite: si no hay `ADMIN_WHATSAPP` configurado no se puede completar el flujo; si el LLM no logra interpretar el audio, se pide al admin que repita los horarios.
- **Control de consumo de IA por clínica (25/11/2026):**
  - Nuevo modelo `api_agente.ConsumoLLM` (migración `api_agente.0004`): organización, origen (agente/asistente/admin), modelo, tokens de entrada/salida/total, costo estimado y referencia.
  - `Organizacion` ahora tiene `limite_tokens_llm_mensual` (0 = sin límite) y `consumo_llm_bloqueado` (migración `sedes.0006`).
  - `llm.chat` comprueba el límite antes de llamar al proveedor y registra el `usage` devuelto después. Si no hay `usage`, estima por longitud del texto. El registro nunca interrumpe la respuesta si falla la medición.
  - Las llamadas del agente, del asistente interno y del flujo de disponibilidad pasan la organización y el origen para imputar el consumo correctamente.
  - Costos configurables con `LLM_COSTO_ENTRADA_POR_MILLON`, `LLM_COSTO_SALIDA_POR_MILLON` y `LLM_MONEDA` (por defecto USD). El cobro real sigue siendo el del proveedor; estos valores sirven para margen y reportes.
  - Administración: el admin de Django muestra `ConsumoLLM` y permite fijar límite/bloqueo en `Organizacion`. Comando de consola: `python manage.py consumo_llm [--organizacion ID] [--limite N] [--bloquear|--desbloquear]`.
  - Recomendación comercial: una API key/cuenta por clínica o instancia; el límite mensual es la segunda barrera. Para varias clínicas en una sola base, el consumo ya queda separado por `Organizacion`.
- **Horarios de sedes: copia masiva y al crear sede (25/11/2026):**
  - `POST /api/horarios-sede/copiar/` copia los turnos de una sede a varias (`origen`, `destinos`, `reemplazar`). Si el destino ya tiene horarios y no se marca reemplazar, se omite; devuelve cuántos se copiaron, omitieron o reemplazaron.
  - En Configuración → Horarios hay un botón **«Copiar a otras sedes»** que preselecciona todas las demás sedes para aplicar el mismo horario a toda la clínica.
  - Al crear una sede, el formulario ofrece **«Horarios de la nueva sede»**: copiar los turnos de una sede existente o dejarlo vacío para configurarlos uno por uno. El backend crea la sede y copia los turnos en la misma operación (`copiar_horarios_de` en `SedeSerializer`).
  - Lógica centralizada en `sedes/horarios.py` (`copiar_horarios`).
- **Atenciones externas y ámbito de los trabajos (25/11/2026):**
  - `TipoTrabajo.ambito` (migración `servicios.0005`): `interno`, `externo` o `ambos`. El agente de WhatsApp solo ofrece `interno` y `ambos`; los trabajos `externo` se omiten del catálogo, la disponibilidad y `preparar_cita`.
  - `JornadaExterna` ya existía (doctor, lugar externo, tipo de trabajo, fecha, horas, cobro, observaciones e historial). Ahora tiene API con filtros (`doctor`, `lugar`, `tipo_trabajo`, `desde`, `hasta`, `q`), nombres legibles y validaciones de ámbito.
  - `LugarExterno` pasó de solo lectura a CRUD para el admin (sin borrado; se desactiva con `activo`). Las clínicas externas se manejan en este catálogo, no como `Sede`, para que no aparezcan en la agenda interna.
  - Validación cruzada: una jornada externa no puede solaparse con una cita interna (`Atencion`) ni con otra jornada del mismo doctor; una cita interna tampoco puede solaparse con una jornada externa. Los tipos `externo` no se aceptan en `Atencion` y los `interno` no se aceptan en `JornadaExterna`.
  - Frontend: nueva página **Atenciones externas** (menú admin) con pestañas **Visitas** y **Clínicas externas**, formularios de alta/edición, filtros por doctor, clínica y rango de fechas. En **Tipos de trabajo** se muestra y edita el ámbito.
  - Las atenciones externas las crea únicamente el administrador; el agente de pacientes no las agenda.
  - **Modo administrador por WhatsApp (26/11/2026):** los números de `ADMIN_WHATSAPP` ya no pausan el hilo al escribir; solo una pausa manual desde el panel detiene al agente. El hilo del admin usa `HerramientasAdmin` y un prompt administrativo: `listar_clinicas_externas`, `listar_doctores_admin`, `consultar_tipos_trabajo_externos`, `listar_atenciones_externas`, `preparar_atencion_externa`, `confirmar_accion` y `cancelar_accion`. El admin puede registrar visitas externas por audio o texto, con resumen y confirmación antes de guardar. Los mensajes del admin se guardan como `HUMANO`, se mapean a rol `user` en el historial y las herramientas administrativas no están disponibles para pacientes.
  - **Migración de sedes a clínicas externas (26/11/2026):** comando `python manage.py migrar_sedes_a_externas --mantener ODEM [--dry-run]`. Crea/actualiza un `LugarExterno` por cada sede que no sea ODEM, desactiva esas sedes, pasa usuarios y doctores propios a ODEM y retira las sedes externas de los doctores. No borra atenciones, pacientes ni historial. Ejecutado: ODEM es la única sede activa; Choloma, Clínica Porteña, CONFIDENTAL, RIVERA CHOLOMA y SAN JORGUE quedaron como clínicas externas. Las 25 atenciones históricas de esas sedes se conservan en las sedes desactivadas.
  - **Indicador en Inicio (25/11/2026):** `GET /api/agente/panel/consumo-ia/` devuelve el total consumido, restante, porcentaje, estado (verde < 70 %, naranja 70–89 %, rojo ≥ 90 % o bloqueado), costo y desglose por origen (agente, asistente, disponibilidad de admin). El componente `ConsumoIA.tsx` muestra un medidor tipo dashboard y barras por origen en la página de Inicio para todos los usuarios autenticados; el costo solo se muestra al admin. Los tokens del agente y del asistente **comparten el mismo límite del periodo de suscripción** (ver corrección del 01/12/2026).
- **`api_agente` completo para texto y audio:**
  - `webhook.py`: valida el secreto de la ruta con `hmac.compare_digest`, ignora grupos y tipos no soportados, deduplica por `wa_message_id` y encola en Celery. Antes de guardar, `vigencia.motivo_para_ignorar` descarta los mensajes atrasados o anteriores al arranque (ver 5.2).
  - `vigencia.py`: filtros de mensajes viejos por marca de tiempo de Evolution y por hora de creación de la tarea en cola (`mensaje_vigente`).
  - `evolution.py`: `enviar_texto` (devuelve el id del mensaje para reconocer su eco) y `descargar_audio`.
  - `llm.py`: cliente compatible-OpenAI con `httpx`; todo por `LLM_*`.
  - `herramientas.py` y `agente.py`: bucle LLM + tools con máximo de 5 iteraciones y 12 mensajes de contexto.
  - `contexto.py`: ejemplos few-shot que se inyectan al prompt; es el lugar para enseñar respuestas nuevas.
  - `transcripcion.py`: `faster-whisper` con el modelo cargado una vez por proceso (caché en memoria, cerrojo para la primera carga). Todo por `WHISPER_*`; el audio llega y se procesa en memoria. Si la GPU configurada no puede cargar el modelo, se reintenta en CPU.
  - `tasks.py`: `procesar_texto` (agente) y `procesar_audio` (descarga la nota de voz, la transcribe, reemplaza el marcador `[audio]` por el texto y sigue el flujo normal; si no se entiende o falla, pide que escriba).
  - `cifrado.py`: Fernet para el contenido de los mensajes.
  - Panel de admin para conversaciones, mensajes y tokens de servicio.
- **Panel del agente de WhatsApp en el frontend (23/11/2026):** módulo "Agente WhatsApp" (`frontend/src/paginas/AgenteWhatsApp.tsx`, visible para `admin` y `recepcionista`). Lista las conversaciones del agente con búsqueda por teléfono o paciente, filtros por estado, sede y agente activo/pausado, y detalle en un panel lateral con los mensajes descifrados (incluye notas de voz transcritas). Permite **pausar o reactivar el agente** en cada hilo sin entrar al admin de Django. La recepcionista solo ve las conversaciones de sus sedes (o sin sede asignada). Incluye métricas de uso: conversaciones totales/activas/pausadas, mensajes de hoy por rol, citas agendadas por el agente en el mes, porcentaje de citas del canal y serie de mensajes de los últimos 14 días. Endpoints (sesión normal, no token de agente): `GET /api/agente/panel/conversaciones/`, `GET /api/agente/panel/conversaciones/<id>/`, `PATCH /api/agente/panel/conversaciones/<id>/actualizar/` y `GET /api/agente/panel/resumen/` (ver `api_agente/panel.py`; el contenido se descifra al leerlo y nunca se expone el ciphertext).
- **Interruptor global del agente (30/11/2026):** nuevo modelo `api_agente.ConfiguracionAgente` (una sola fila, migración `api_agente.0007`). `activo=False` detiene al agente en **todas** las conversaciones a la vez, sin importar el estado de cada hilo: los mensajes del paciente se siguen guardando y aparecen en el panel, pero no se llama al LLM ni se envía respuesta automática, así que no gasta tokens. Sirve para atender un día a mano y volver a encenderlo cuando se quiera. El webhook no encola la tarea y, además, `procesar_texto`, `procesar_audio` y `procesar_admin` comprueban el interruptor al ejecutarse (protege tareas que ya estaban en la cola). Las respuestas a **recordatorios de citas** siguen atendiéndose porque son deterministas y no usan el LLM, igual que ya ocurría en los hilos pausados. Endpoints: `GET/PATCH /api/agente/panel/estado/` (ver admin y recepción; solo el admin cambia el estado; `motivo` y `actualizado_por` quedan registrados) y `agente_habilitado` en `GET /api/agente/panel/resumen/`. En el frontend, la página **Agente WhatsApp** muestra un recuadro con el estado, el botón **Apagar agente** / **Encender agente** (solo admin) y una alerta cuando está apagado. También se puede cambiar desde el admin de Django. Borrar una conversación elimina también su pausa: si ese número vuelve a escribir se crea un hilo nuevo con `agente_activo=True` y el agente responde (si el interruptor global está encendido); test en `NumeroBorradoTests`. 11 tests en `api_agente.test_control`.
- **Manuales de usuario y de aplicación (30/11/2026):** `docs/manuales/manual-usuario.md` (versión 2.0) documenta **todos los módulos del menú** —acceso, navegación, Inicio, Métricas, Pacientes, Documentos, Historia clínica, Atenciones, Lista de espera, Doctores, Especialidades, Tipos de trabajo, Asistente IA, Atenciones externas, Caja, Sedes, Suscripción, Configuración, Personal, Agente WhatsApp y Recordatorios— con **41 capturas reales** en `docs/manuales/capturas/` (una carpeta por módulo, archivo principal e interacciones), componentes, procedimientos, estados/colores, permisos por rol y problemas frecuentes. Las capturas se tomaron con un navegador headless contra la aplicación; se usaron usuarios temporales de demostración que se eliminaron al terminar y no se guardaron credenciales en el repositorio. `docs/manuales/manual-aplicacion.md` (versión 2.0) documenta arquitectura y **todos los módulos** con ubicación del código, modelos, componentes, endpoints con permisos y filtros, flujo de datos, reglas de negocio, pruebas y diagnóstico, además de tareas asíncronas, integraciones, despliegue y la convención de capturas; incluye **19 capturas** de referencia. Pendiente: revisar el texto con el equipo y actualizar capturas cuando cambie la interfaz. También se exportaron a Word con Pandoc: `docs/manuales/Manual-Usuario-LUNA-IA.docx` (41 imágenes incrustadas) y `docs/manuales/Manual-Aplicacion-LUNA-IA.docx` (19 imágenes), ambos con índice automático y tablas.
- **Consumo de tokens por periodo de suscripción (01/12/2026):** el panel y el límite de IA se calculaban desde el **día 1 del mes calendario** (`inicio_del_mes`), así que el consumo volvía a 0 al cambiar de mes aunque la suscripción siguiera vigente (caso real: periodo 30/11→30/12 y 596,723 tokens de noviembre desaparecidos del indicador el 01/12). Ahora `api_agente.consumo.periodo_consumo()` ancla el consumo a `Suscripcion.periodo_inicio`/`periodo_fin`: sigue contando durante todo el periodo pagado y solo vuelve a cero cuando se renueva o se paga de nuevo (el webhook de Paddle o la activación manual actualizan `periodo_inicio`). En prueba se usa `Suscripcion.creada`; sin suscripción se mantiene el mes calendario como respaldo. `verificar_limite`, `tokens_usados_periodo` (alias `tokens_usados_mes`), el comando `consumo_llm` y `GET /api/agente/panel/consumo-ia/` usan el mismo periodo; la respuesta añade `periodo_fin`, `limite_tokens_mensual` y `periodo_meses`, y la tarjeta **Salud de la IA** muestra el rango y avisa que no se reinicia el día 1. El límite del periodo se escala por los meses pagados (`limite_tokens_llm_mensual × meses`), de modo que un plan anual conserva la cuota mensual contratada sin reiniciarla cada mes. 6 tests nuevos en `api_agente.test_consumo`; 274 tests de `api_agente` + `suscripciones` en verde.
- **Página Métricas del ERP (23/11/2026):** módulo "Métricas" (`frontend/src/paginas/Metricas.tsx`, `frontend/src/api/analitica.ts`) que consume los endpoints de `/api/analitica/` y renderiza tarjetas y gráficas con Ant Design Charts. Filtra por rango de fechas y sede; por defecto usa **del primero del mes actual hasta hoy** y el rango se puede limpiar (vuelve a ese valor) o restablecer con el botón "Mes actual". Las fechas se envían en ISO `AAAA-MM-DD` y el mes como `AAAA-MM`. `atendidos-mes` acepta `mes=AAAA-MM` o `desde`/`hasta`, así la gráfica de pacientes atendidos cubre **todo el rango** (no solo un mes). Las gráficas con muchas fechas o categorías usan **scroll horizontal** para que se vean todos los puntos. Los KPIs y gráficas se muestran según el rol (mismo criterio que `analitica/politicas.py`: el admin ve todo, recepción no ve ingresos, el doctor solo su agenda y el asistente un subconjunto). Incluye citas del rango, pacientes atendidos del rango, cobrado en el rango, citas de hoy por estado, atendidos por día, citas por hora, por tipo de trabajo, por sede e ingresos (solo admin). El backend sigue validando rol y sedes en cada llamada.
- **Despliegue de producción en Docker (23/11/2026):** se añadieron `backend/.dockerignore`, `backend/Dockerfile`, `infra/Caddyfile` e `infra/docker-compose.prod.yml`. La imagen usa `python:3.12-slim` con `build-essential`, `libpq-dev`, `ffmpeg` y `tzdata`; al arrancar ejecuta `collectstatic`, `migrate` y Gunicorn. El compose levanta PostgreSQL 16, Redis, backend, worker de Celery, Caddy (sirve el `frontend/dist`, `/static` y `/media`, y proxya `/api` y `/admin` con `X-Forwarded-Proto=https`), Cloudflare Tunnel bajo el perfil `tunnel` y Evolution API (su webhook apunta a `http://backend:8000`). Los estáticos comparten el volumen `static_data`; `backend/media` se monta en backend y Caddy. El despliegue está pensado para una VM Rocky Linux con Cloudflare Tunnel: no requiere abrir puertos 80/443 ni IP pública. Los `.env` de producción deben conservar `TOTP_ENCRYPTION_KEY` y `MENSAJES_ENCRYPTION_KEY`, apuntar `DATABASE_URL` a `postgres`, `REDIS_URL` a `redis`, `EVOLUTION_BASE_URL` a `evolution-api` y `FRONTEND_URL`/`ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS` al dominio público.
- **Registro de pacientes:** datos acumulables entre mensajes, fecha en formato hondureño (`DD/MM/AAAA`) o ISO, edad calculada y DNI obligatorio para adultos. Django descarta la fecha o el DNI que el modelo proponga si el paciente no los escribió (guardas `_fecha_mencionada`/`_identidad_mencionada`) y los vuelve a pedir conservando el resto del borrador.
- **Argumentos del modelo:** las tools validan los ids (`_entero`) antes de consultar; un `sede_id` o `paciente_id` no numérico devuelve error al modelo en vez de romper el worker.
- **Comando de diagnóstico:** `manage.py probar_llm` prueba el modelo contra 13 frases (incluye fugas de datos y temas ajenos); con `--respuestas` muestra la respuesta final que vería el paciente usando herramientas simuladas (no escribe en la BD).
- **Asistente interno del ERP (sección 5.4) — implementado en `analitica`:**
  - `views.py`: endpoints `citas-hoy`, `atendidos-mes`, `por-servicio`, `por-hora`, `por-sede` e `ingresos` con formato común `{titulo, tipo_grafica, ejes, datos, total, filtros}`; rango máximo de 366 días. `atendidos-mes` acepta `mes=AAAA-MM` (mes completo) o `desde`/`hasta` (todos los días del rango).
  - `politicas.py`: matriz de consultas por rol. Admin ve todo (incluye ingresos); recepcionista no ve ingresos; asistente solo agenda del día, por hora y por servicio; doctor solo su propia agenda.
  - `registros.py`: herramienta `consultar_registros` (pacientes, doctores, especialidades, tipos de trabajo, sedes, atenciones, lista de espera, pagos, pagos a doctores, jornadas externas, personal) con filtros tipados, agrupación, `limite` ≤ 50 y `suma_total`. Excluye a propósito DNI, correo, dirección, datos clínicos e ids.
  - `estrategia.py`: herramienta `analisis_estrategico` (ver 5.4). Cada sección aparece solo si el rol tiene acceso; las citas respetan el alcance por sede y por doctor. Las proyecciones son una regresión lineal sobre los meses completos.
  - `asistente.py`: vista `POST /api/analitica/asistente/`, prompt por rol, persistencia de conversaciones (`ConversacionAsistente`/`MensajeAsistente`, últimos 10 mensajes), endpoints `asistente/conversaciones/` (listar, ver, borrar; privadas por usuario), 503 si el LLM falla y respaldo con los datos si la redacción sale vacía.
  - **Llamadas escritas como texto:** si el modelo devuelve la llamada con marcas DSML en el contenido, se parsea y se ejecuta (`api_agente/llamadas_textuales.py`, compartido con el agente de WhatsApp). Las marcas nunca llegan al usuario.
  - **Frontend:** `frontend/src/paginas/Asistente.tsx` (chat, gráficas con color por categoría, historial de conversaciones, sugerencias por rol) y entrada "Asistente IA" en el menú.
- **Seguridad de sesión y permisos (23/11/2026):** settings de cookies (HttpOnly, SameSite, Secure en producción), expiración por inactividad de 8 h, HSTS/SSL redirect y cabeceras (`X-Frame-Options`, `nosniff`, `Referrer-Policy`), configurables por entorno (ver §6 y `.env.example`). El test intermitente de 2FA se corrigió fijando el reloj TOTP también al confirmar el dispositivo: el código y su validación caen siempre en el mismo paso de 30 s (se ejecutó `users.test_2fa` 5 veces seguidas sin fallos). `django-axes` quedó probado: bloqueo por usuario+IP, `429` con `Retry-After`, no bloquea al resto de la red y se reinicia con un login correcto. Se añadió una auditoría automática de permisos por endpoint (anónimo rechazado, recepcionista sin módulos de admin, doctor sin escritura de catálogos) y la validación de que el doctor de una historia/odontograma tenga la sede asignada.
- **Correo e invitaciones (23/11/2026):** el envío usa SMTP real por variables de entorno (Gmail con contraseña de aplicación en demo; proveedor transaccional en producción). `send_mail` ya no falla en silencio: si el SMTP rechaza el envío, la invitación se elimina y la API responde 400 con un mensaje claro. El comando `manage.py probar_correo <destino>` envía una prueba y muestra el SMTP configurado; se añadieron `EMAIL_USE_SSL` y `EMAIL_TIMEOUT`. En la máquina de desarrollo quedó configurado Gmail (`smtp.gmail.com:587`, TLS) y el envío se verificó a `carlosdario13hent@gmail.com`. El `.env` debe guardarse en UTF-8 **sin BOM**: con BOM, django-environ imprime `Invalid line` al leer la primera línea.
- **Invitaciones: motivo visible del rechazo (24/11/2026):** el modal `FormInvitacion` ahora pinta el error del backend en un `Alert` dentro del modal y bajo el campo que lo provocó (`correo`, `rol` o `sedes`), además del aviso flotante. Antes el `400` solo salía como toast efímero y en móvil parecía que «Enviar invitación» no hacía nada. El rechazo por correo duplicado ahora orienta: «Ya existe un usuario con este correo. Búscalo en la lista del personal o usa otro correo.» (el `400` de 51 bytes que se veía en los logs era exactamente `{"email":["Ya existe un usuario con este correo."]}`).
- **Tratamiento equivocado al agendar (25/11/2026):** el agente podía guardar la cita con un tratamiento distinto al que el paciente pidió (caso real: «endodoncia» quedó como «brackets superiores», L 3,250 en vez de L 800). Causa: `_tratamiento_mencionado` aceptaba coincidencias débiles (con 4 letras, un «este» cualquiera activaba «estéticos») y revisaba **todo** el historial del hilo, así que un «brackets» dicho días antes validaba el id que mandaba el modelo. Ahora exige palabras de 5+ letras o similitud ≥ 0,85 y solo mira los últimos 12 mensajes del paciente (`VENTANA_TRATAMIENTO`); la búsqueda del catálogo (`consultar_tratamientos`) mantiene los prefijos cortos con `_coincide_busqueda`. Además, la confirmación determinista ahora dice tratamiento, doctor y sede **guardados en la cita**, no solo fecha y hora. Tests nuevos en `api_agente.test_citas_gestion`: mención vieja no valida el id, «este» no activa «estéticos», se toleran errores de escritura y la confirmación muestra el tratamiento real.
- **Duplicados de pacientes (25/11/2026):** `PacienteSerializer.validate` ahora rechaza registrar dos veces al mismo paciente aunque no tenga DNI ni teléfono. Reglas: la identidad repetida devuelve un error claro bajo ese campo (antes podía llegar al `IntegrityError` de la BD); si el nombre y los apellidos normalizados (minúsculas, sin tildes, espacios simples) coinciden y la fecha de nacimiento es la misma o falta en alguno, se rechaza indicando qué paciente ya existe (id, nacimiento, identidad, teléfono, sede y si está inactivo). Dos homónimos con fechas de nacimiento distintas se permiten. Para un homónimo real, el request puede enviar `confirmar_duplicado=true` y el frontend muestra un `Modal.confirm` («Es otra persona, registrar») antes de reintentar. Aplica también al alta por WhatsApp porque el agente usa el mismo serializador. 7 tests nuevos en `pacientes.test_gestion` (duplicado sin DNI/teléfono, tildes/mayúsculas, sin fecha, homónimo confirmado, fechas distintas, identidad repetida y edición del mismo paciente). En la BD hay un duplicado previo: «Kevin Alexander Mejia» (ids 9 y 10, ambos inactivos y sin citas ni historias).
- **Acuse de invitación enviada (24/11/2026):** al confirmar el envío, el modal se cierra y la página Personal muestra un `Alert` de éxito cerrable («Invitación enviada a …»), porque el toast de `message` no se veía. Además, `main.tsx` envuelve la app en el componente `App` de antd y `FormInvitacion` usa `App.useApp()`, que es la forma soportada de mostrar mensajes con React 19 (los métodos estáticos de `message` no renderizan en esta combinación antd 5 + React 19).
- **Documentos clínicos (25/11/2026):** app `documentos` con modelo `Documento` (paciente, sede, tipo radiografía/foto/consentimiento/estudio/otro, título, descripción, archivo, `subido_por` e historial con `simple-history`). Los archivos se guardan en `backend/private_media` (volumen en producción), **fuera de `MEDIA_ROOT`**, así que Caddy no los publica: se descargan por `/api/documentos/<id>/archivo/` con sesión y permisos, y `?descargar=1` fuerza la descarga. API `/api/documentos/`: listar con filtros `paciente`, `atencion`, `historia`, `tipo`, `sede` y `q`; subir por multipart; borrar solo el admin (elimina también el archivo). Validaciones: PDF/JPG/PNG/WEBP, máximo 20 MB (`DOCUMENTOS_TAMANO_MAXIMO_MB`), paciente visible y sede permitida; la recepción solo ve los documentos de sus sedes. **Vinculación clínica:** `atencion` y `historia` son opcionales (SET_NULL), deben ser del mismo paciente y sede, y si la historia pertenece a una atención, tiene que coincidir; así el mismo archivo sirve para la cita y la historia sin duplicarlo. El serializer devuelve `atencion_resumen` y `historia_resumen`; el listado filtra por ambos. Pantalla **Documentos** en el menú: buscar paciente, filtrar por tipo/sede/texto, subir con arrastrar y soltar, elegir atención/historia (autocompleta la sede; si la historia tiene cita, la selecciona), ver imágenes, descargar y borrar (admin). 13 tests en `documentos.tests`. `backend/private_media` debe incluirse en el backup junto con PostgreSQL. MinIO sigue pendiente: hoy se usa almacenamiento local privado y `django-storages` queda listo para conectarlo.
- **Mensajes con el agente pausado (25/11/2026):** el webhook ya no guarda nada en un hilo con `agente_activo=False`: ni mensajes ni actividad. Si escribe el personal desde el WhatsApp de la clínica o el número `ADMIN_WHATSAPP`, el hilo se pausa y ese mensaje tampoco se registra; si el número es nuevo, no se crea conversación. La conversación solo se guarda cuando el agente está activo en ese chat; al reactivarlo, el historial anterior a la pausa sigue visible y se vuelven a guardar los mensajes nuevos. Tests actualizados en `api_agente.test_webhook` (hilo pausado, mensaje del personal, número admin y número nuevo).
- **Eliminar conversaciones del panel (25/11/2026):** `DELETE /api/agente/panel/conversaciones/<id>/` borra la conversación y sus mensajes en cascada. Solo el administrador puede hacerlo (recepción recibe 403) y el queryset respeta las sedes visibles. En la página Agente WhatsApp, la columna Acciones tiene un botón de eliminar con confirmación, visible solo para admin; al borrar la conversación abierta se cierra el detalle. Tests en `api_agente.test_panel`.
- **Asistente: formato y gráficas (25/11/2026):** el chat interpreta Markdown sencillo (`**negrita**`, listas con `-`, listas numeradas, `código` y encabezados) en vez de mostrar los asteriscos, y el prompt pide respuestas naturales, ordenadas y sin tablas. La gráfica admite `barras`, `pastel`, `puntos` y `linea` (`Column`/`Pie`/`Scatter`/`Line` de `@ant-design/charts` con la paleta de la marca y, en pastel, formato de dona con leyenda). El modelo pide el tipo con el argumento `grafica` en `consultar_registros` o en las consultas analíticas; los registros agrupados se convierten al formato de gráfica con `_grafica_desde_grupos`. Probado: «gráfico de pastel de las citas de mañana por sede» responde con **Choloma: 2** y **Clínica Porteña: 1** y dibuja la dona. Se añadió una sugerencia con gráfico. Tests nuevos en `analitica.test_asistente`.
- **Asistente interno: varias consultas por pregunta (25/11/2026):** preguntar «cuántas citas hay mañana, en qué sedes y qué doctores» devolvía «no pude obtener esa información». El modelo sí pedía tres consultas (por sede, por doctor y el listado), pero el backend ejecutaba **solo la primera** y, además, esa primera usaba el filtro `fecha`, que no existía en `atenciones` (solo `fecha_desde`/`fecha_hasta`), así que el resultado era un error y se respondía con el texto de respaldo. Ahora `AsistenteView` ejecuta todas las consultas del turno (hasta 3) y le pasa todos los resultados al modelo para redactar; si el modelo no redacta, el respaldo combina los resultados. `registros.py` añadió el filtro exacto `fecha` en atenciones, pagos, pagos a doctores y jornadas, y `agrupar_por: doctor` en atenciones (nombre y apellido), con soporte de agrupación por varias columnas. El prompt indica usar `fecha` para un día concreto y que puede pedir varias consultas en la misma respuesta. Probado en producción: responde «3 citas, 2 en Choloma y 1 en Clínica Porteña; Carlos Garcia 2 y Hector Sierra 1» con el detalle. Tests nuevos en `analitica.test_asistente` y `analitica.test_registros`.
- **Icono y título del sitio (25/11/2026):** `frontend/index.html` ya no muestra el rayo de Vite: usa `favicon.ico` (16/32/48/64), `favicon-32.png`, `favicon-16.png`, `favicon.svg`, `apple-touch-icon.png` (180) e `icon-192/512.png`, todos generados desde `frontend/public/img/logoLuna.jpeg` con el fondo muestreado del propio logo. Se añadió `manifest.webmanifest` (nombre, colores e iconos para instalar en el móvil), `lang="es"`, `theme-color` teal y el título «LUNA-IA | Clínica Odontológica». Los navegadores cachean el favicon: para verlo hay que recargar sin caché o abrir una pestaña nueva.
- **Historia clínica y odontograma (23/11/2026):** modelos `HistoriaClinica`, `Odontograma` y `HallazgoDental` (numeración FDI 11-48 y 51-85, caras y estados) con `simple-history`, migración `pacientes.0006`; endpoints `/api/historias-clinicas/` y `/api/odontogramas/` con filtros por paciente/sede/fecha y acción `historial/` para auditoría. La pantalla `HistoriaClinica.tsx` permite buscar al paciente, registrar entradas con todos sus campos, editarlas sin borrarlas, ver la auditoría de cada registro y guardar odontogramas.
  - **Odontograma animado e interactivo (`componentes/OdontogramaDental.tsx`):** dibuja las piezas con SVG y una animación de entrada escalonada; alterna dentición permanente/temporal; las piezas con hallazgos se pintan con el color del estado registrado (leyenda incluida) y muestran un contador si tienen varios. En los odontogramas guardados, al hacer clic en una pieza se abre un Popover con su información; los hallazgos también se listan como etiquetas con botón para quitarlos. En el editor, el clic selecciona la pieza para agregar/quitar hallazgos por cara, estado y observación. Los odontogramas guardados se pueden editar (PATCH que reemplaza los hallazgos) o eliminar hallazgos sueltos sin abrir el editor. Incluye "Copiar último" para partir del odontograma anterior.
  - **Corrección del guardado (23/11/2026):** los formularios de historia y odontograma usan `forceRender` para que `setFieldsValue` se aplique con el formulario montado, y `validateFields` se captura para que un campo inválido muestre el error en vez de dejar el modal sin respuesta. El odontograma ya no usa un formulario anidado: los hallazgos viven en estado de React y se envían al guardar.
- **Suscripción SaaS con Paddle (30/11/2026):** app `suscripciones` con `Plan`, `Suscripcion` (una por organización), `FacturaSuscripcion` y `EventoPasarela` (idempotencia por `evento_id`); historial con `simple-history`. Los precios, límites y IDs de precio de Paddle (`pri_...`) se editan en el admin. Al crear una `Organizacion` se crea una suscripción en prueba de `SUSCRIPCION_DIAS_PRUEBA` (14 por defecto). Endpoints: `GET /api/suscripciones/planes/`, `GET /api/suscripciones/actual/`, `POST /api/suscripciones/checkout/` (solo admin), `POST /api/suscripciones/portal/`, `POST /api/suscripciones/activar/` (solo admin; modo manual o soporte), `GET /api/suscripciones/facturas/` y `POST /api/suscripciones/webhooks/paddle/`. La pasarela es abstracta (`pasarelas/`: `manual` y `paddle`) y se elige con `PASARELA_PROVEEDOR`; `PASARELA_MODO=sandbox|produccion` cambia la URL base. El checkout es alojado: la tarjeta nunca pasa por Django. El webhook valida `Paddle-Signature` (HMAC-SHA256 del cuerpo crudo, tolerancia de 5 min por defecto) y mapea activación, renovación, pago fallido, cancelación y reembolso; el pago completado crea la factura por id de transacción. El estado efectivo considera prueba, periodo y `SUSCRIPCION_DIAS_GRACIA` (7); una cancelada conserva acceso hasta el fin del periodo. `aplicar_plan` copia `limite_tokens_llm` a `Organizacion`. Frontend: página **Suscripción** (solo admin en el menú) con estado, planes mensual/anual, checkout, portal de Paddle, facturas y activación manual; banner para el admin cuando está morosa, vencida o la prueba termina en ≤3 días. En desarrollo el proveedor por defecto es `manual` (no cobra) para demostrar el flujo. El comando `crear_catalogo_paddle` crea en Paddle un producto por plan con precios mensual/anual, prueba de 7 días y overrides GBP/EUR/AUD, y guarda `producto_externo_id` y `price_externo_*` en `Plan` (idempotente, con `--dry-run`). El checkout se completa en la ruta pública `/pagar` con Paddle.js (client token en `PASARELA_CLIENT_TOKEN`); el *default payment link* de Paddle apunta a `FRONTEND_URL/pagar` y el webhook del sandbox ya está registrado con su secreto en `PASARELA_WEBHOOK_SECRET`. **Cambios de plan (30/11/2026):** si ya hay suscripción externa, el checkout se bloquea con `409 cambio_plan_requerido` y se usa `PATCH /subscriptions/{id}` sobre la misma suscripción. `POST /api/suscripciones/cambio/preview/` devuelve el prorrateo y `POST /api/suscripciones/cambio/` lo aplica con `SUSCRIPCION_PRORRATEO_MODO=prorated_immediately`: Paddle descuenta los días no usados y cobra la diferencia a la tarjeta; si el crédito supera el cobro, queda como saldo a favor del cliente y se aplica a futuras facturas (`GET /api/suscripciones/credito/`). En trial Paddle exige `do_not_bill`, así que el cambio no genera cobro. Un candado de `SUSCRIPCION_MINUTOS_CHECKOUT` (30) y el `checkout_pendiente_id` impiden dos checkouts simultáneos. El webhook ignora (y registra en `EventoPasarela.error`) eventos de una suscripción distinta a la vinculada, salvo que la anterior esté cancelada/vencida y llegue una activación nueva. **Límites de IA (30/11/2026):** se subieron a Básico 2M, Profesional 10M y Clínica 25M tokens/mes (migración `suscripciones.0005`), con las características visibles actualizadas y sincronización del límite de las organizaciones existentes. **Módulos y límites por plan (30/11/2026):** `Plan.modulos` (migraciones `0006`/`0007`) define los módulos incluidos; `SuscripcionMiddleware` bloquea con `403 modulo_no_incluido` toda la API del módulo y deja solo lectura si la suscripción venció (los superusuarios pasan). `GET /api/suscripciones/acceso/` entrega módulos, límites y uso; el frontend filtra el menú, bloquea rutas y desactiva “Nueva sede”/“Invitar” al llegar al límite. `SedeViewSet` e `InvitacionViewSet` validan `limite_sedes`/`limite_usuarios` (las invitaciones pendientes cuentan). **Bajada de plan (30/11/2026):** `_validar_limites_del_plan` rechaza con `409 limites_excedidos` el cambio a un plan con menos sedes/usuarios de los existentes. El frontend abre un modal con las sedes activas; `sedes_conservar` debe traer exactamente el límite del plan nuevo, el preview no desactiva nada y el cambio desactiva (nunca borra) las no seleccionadas. Si hay usuarios excedentes, el modal bloquea y enlaza a Personal. **Reactivación (30/11/2026):** `SedeViewSet.perform_update` y `UsuarioViewSet.update` validan que al pasar de inactivo a activo no se supere el límite; el formulario de Sede deshabilita el switch y Personal el botón Activar cuando no hay cupo. 49 tests en `suscripciones.tests`. Pendiente (fase 3): middleware que bloquee escrituras y tareas Celery de expiración/dunning; hoy el estado se calcula al leer y el bloqueo es solo visual.
- **Paddle.js listo para live (30/11/2026):** en `Pagar.tsx` el entorno solo se declara con `Paddle.Environment.set('sandbox')` cuando `PASARELA_MODO` no es producción (live es el modo por defecto de Paddle.js). `GET /api/suscripciones/config/` añade `cliente_id` (ID de cliente de Paddle `ctm_...`) solo para sesiones autenticadas, y `Paddle.Initialize()` lo pasa como `pwCustomer` para Paddle Retain (recuperación de cobros y cambio de tarjeta). `backend/.env.example` documenta las credenciales live (client token `live_`, API key sin `_sdbx`, secreto `pdl_ntfset_...`). El catálogo live y las credenciales siguen pendientes: la cuenta live no tiene productos, precios, dominios ni destinos, y el MCP `paddle-live` está en solo lectura.
- **Allowlist de IPs del webhook (30/11/2026):** `PASARELA_WEBHOOK_IP_ALLOWLIST` (True por defecto) hace que `verificar_webhook` compare la IP del cliente (`CF-Connecting-IP`, luego `X-Forwarded-For`, luego `REMOTE_ADDR`) contra `{base}/ips` de Paddle (`api.paddle.com` en live, `sandbox-api.paddle.com` en sandbox). La lista no se hardcodea: se cachea una hora y, si la consulta falla, no se bloquea la entrega (la firma HMAC sigue autenticando). En tests se desactiva en la clase del webhook. 44 tests de `suscripciones` en verde.
- **Tratamientos por WhatsApp (30/11/2026):** el agente detecta especialidades ajenas a odontología (neurología, cardiología, dermatología, psicología, etc.) y responde con un texto fijo que aclara que solo atiende odontología y muestra el catálogo, **sin llamar al LLM ni avisar al admin**. Para un tratamiento odontológico que no está en el catálogo, avisa al admin una sola vez por motivo cada 24 h (`ConversacionWhatsApp.avisos_tratamiento`, migración `api_agente.0006`); `solicitar_revision_administrador` devuelve `tratamientos_disponibles` y `ya_avisado`, y el prompt/few-shot ordenan mostrar el catálogo al paciente. 4 tests en `api_agente.test_tratamientos`.
- **Almacenamiento por plan (01/12/2026):** `Plan.limite_almacenamiento_gb` (migración `suscripciones.0008`) define el espacio de documentos clínicos: **Básico 10 GB, Profesional 50 GB y Clínica 150 GB** (0 = sin límite). `Documento.tamano_bytes` (migraciones `documentos.0003/0004`) guarda el tamaño al subir; `suscripciones.acceso.uso_almacenamiento()` suma los documentos de la organización y `validar_almacenamiento()` rechaza con `400` una subida que supere el plan (los superusuarios no tienen tope). `GET /api/suscripciones/acceso/` devuelve `almacenamiento` (límite, usado, disponible, porcentaje y `puede_subir`); la página **Suscripción** muestra el uso y los planes incluyen su cuota, **Documentos** muestra el espacio y desactiva la subida al llenarse, e **Inicio** muestra una tarjeta con usado/disponible y barra de progreso. Las **bajadas de plan** se bloquean con `409 limites_excedidos` si los documentos superan la cuota del plan nuevo (`almacenamiento` en la respuesta); el frontend muestra un aviso con enlace a Documentos y no permite continuar hasta liberar espacio. 4 tests nuevos (3 en `documentos`, 1 en `suscripciones`); 673 tests en total, todos en verde.
- **Tests:** 673 en total, todos en verde (incluye 50 de suscripciones: prueba automática, permisos de checkout/activación, firma e idempotencia del webhook, activación, factura, pago fallido, cancelación, periodo de gracia, catálogo de Paddle, configuración pública de Paddle.js, bloqueo de doble checkout, cambio de plan con prorrateo, crédito a favor y protección contra eventos de otra suscripción). `analitica` cubre formato de endpoints, permisos por rol y sede, registros, llamadas textuales, conversaciones, proyecciones y contenido del análisis estratégico; `api_agente` cubre webhook, deduplicación, cifrado, borradores, confirmación explícita, aislamiento de pacientes por teléfono, pausa del agente, limpieza de ` thinking`, argumentos inválidos, alta de pacientes, cancelación/modificación de citas, avisos al administrador, transcripción de audio (caché del modelo, idioma, VAD, fallos y respaldo), descarte de mensajes atrasados o anteriores al arranque y el panel del agente (permisos por rol y sede, descifrado, pausa/reactivación y métricas); `pacientes` cubre historia clínica, odontograma y coherencia doctor-sede; `users` cubre invitaciones, 2FA, recuperación, fallo de envío de correo, bloqueo de intentos con `django-axes` y auditoría de permisos por endpoint.

### 15.3 Cómo probar el agente

1. Levantar infra, `runserver` y el worker (reiniciarlo tras cada cambio en `tasks.py`, `agente.py` o `.env`).
2. Escribir por WhatsApp al número vinculado desde **otro** teléfono.
3. Frases útiles: `hola`, `¿qué sedes tienen?`, `quiero una cita mañana en San Pedro`, `quiero registrarme, me llamo ...`.
4. Para tomar el hilo como persona: escribir desde el WhatsApp de la clínica (pausa automática) o usar las acciones del admin. Luego "Reactivar el agente" en el admin.
5. Prueba sin WhatsApp ni BD: `manage.py probar_llm --respuestas`.
6. Para enseñar una respuesta nueva: agregar la tupla `(mensaje, respuesta)` en `api_agente/contexto.py`. No hace falta migración ni reiniciar el worker si solo se cambian ejemplos (el módulo se recarga con el proceso; reiniciar el worker si se editó mientras corría).
7. Para probar el audio: enviar una nota de voz con el worker escuchando también la cola `audio` (`-Q default,audio`). La primera vez descarga el modelo de Whisper y tarda más. Si la transcripción falla o no se entiende, el agente pide que se lo escriban.
8. Para probar el filtro de mensajes viejos: apagar Django y el worker, escribir por WhatsApp y volver a arrancar. Al reconectar, Evolution reenvía el evento con una marca de tiempo antigua: el webhook debe registrarlo en el log como ignorado y no debe aparecer respuesta. Con un mensaje nuevo (enviado con el sistema encendido) el agente responde normal.
9. Panel del agente: entrar al ERP con `admin` o `recepcionista` → menú **Agente WhatsApp**. Abrir un hilo para ver los mensajes descifrados, pulsar **Pausar** / **Reactivar** para cambiar quién responde y revisar las métricas arriba. La recepcionista solo ve las conversaciones de sus sedes. El recuadro superior tiene el **interruptor global**: el admin puede **Apagar agente** para que nadie reciba respuestas automáticas (los mensajes se siguen guardando) y **Encender agente** para reactivarlo; la recepcionista solo ve el estado.
10. Recordatorios: entrar como admin o recepción → menú **Recordatorios** → elegir la fecha (por defecto mañana). La tabla muestra a quién se le envió, quién confirmó y quién pidió reprogramar. El admin puede usar **Enviar** en una fila (solo esa cita), **Reenviar** si ya se había mandado, **Enviar a todos los pendientes** y **Enviar resumen al admin**.
11. n8n: abrir `http://127.0.0.1:5678` (en un servidor, con túnel SSH `ssh -L 5678:127.0.0.1:5678 usuario@servidor`). El workflow **LUNA-IA · Recordatorios de citas** debe estar activo y usar la credencial **LUNA-IA · Token de servicio** (Header Auth: `Authorization: Bearer <token>`). El horario está en el nodo **Todos los días 16:00**.
12. Si se crea otro token con `manage.py crear_token_agente <nombre>`, actualizar la credencial Header Auth de n8n. El valor solo se muestra una vez. Para probar sin esperar a las 16:00, ejecutar a mano el workflow desde la UI (o enviar la cita a la fecha de mañana y pulsar **Enviar** en su fila del ERP).

### 15.4 Límites conocidos y pendientes

- **Audio:** implementado con `faster-whisper` (ver 15.2). La primera transcripción descarga el modelo a la caché de Hugging Face (decenas o cientos de MB según `WHISPER_MODEL`); si no está instalado `faster-whisper`, el agente pide al paciente que escriba en vez de romper el worker. El audio nunca se guarda en disco ni en BD: solo el texto transcrito. Verificado de punta a punta con un WAV en español (`tiny`, CPU). Se fija `av>=11,<17` porque PyAV 19 rechaza `metadata_errors`, que faster-whisper usa al decodificar. Si la GPU carga el modelo pero falla al transcribir (caso típico en Windows: `Library cublas64_12.dll is not found`), `transcripcion.py` recarga el modelo en CPU y reintenta una vez; el proceso queda en CPU. En máquinas sin cuBLAS conviene poner `WHISPER_DEVICE=cpu` para no perder el primer intento.
- **Mensajes al reiniciar:** el filtro de `vigencia.py` es por tiempo: se ignoran los mensajes con más de `WHATSAPP_MENSAJE_MAX_ANTIGUEDAD_SEGUNDOS` (300 s) y los enviados más de `WHATSAPP_ARRANQUE_TOLERANCIA_SEGUNDOS` (90 s) antes de arrancar. Subir o bajar esas variables ajusta el rigor; el filtro no borra la conversación existente, solo evita responder mensajes viejos.
- **Notificaciones internas:** `api_agente/notificaciones.py` avisa por WhatsApp al número de `ADMIN_WHATSAPP` cuando el agente crea, modifica o cancela una cita, o cuando el paciente pide un tratamiento fuera del catálogo. Es informativo: si el envío falla, la acción del paciente no se interrumpe. Los recordatorios programados están implementados con n8n (ver 15.2).
- **Suscripciones (pendientes):** el catálogo de sandbox ya está creado (3 productos, 6 precios, trial de 7 días y overrides), con client token, default payment link y webhook configurados. Los módulos y límites por plan ya se aplican en API y frontend, y las bajadas de plan se bloquean si dejan sedes/usuarios excedentes. Falta programar tareas Celery para expirar pruebas, marcar morosas y enviar correos de dunning (hoy el estado se calcula al leer). Queda pendiente validar los límites también en el admin de Django si se crean sedes/usuarios por ahí, y limpiar los datos actuales que ya están por encima del plan (hoy Básico con 2 sedes). Para producción hay que aprobar la cuenta, recrear productos/precios live, crear client token y default link live, registrar el webhook del dominio y usar `PASARELA_MODO=produccion`.
- **Recordatorios (límites):** se envía un mensaje por cita, no uno consolidado por paciente; si un número tiene varias citas el mismo día recibirá varios mensajes. "No podré asistir" no cancela la cita automáticamente: se avisa al administrador y se ofrece reprogramar, para que la clínica decida si libera el cupo. Con Meta Cloud API hace falta una plantilla aprobada (ver 15.2). La UI de n8n se deja solo en `127.0.0.1:5678`; para verla desde Windows hay que usar un túnel SSH. El workflow usa `http://backend:8000`, que solo resuelve dentro de la red de Docker de producción. El volumen `n8n_data` guarda el workflow y la credencial cifrada; conviene incluirlo en el backup junto con `N8N_ENCRYPTION_KEY`. n8n conserva las ejecuciones 7 días (`EXECUTIONS_DATA_PRUNE`); el endpoint de envío devuelve solo contadores a n8n y el resumen no devuelve el texto con nombres de pacientes, para no dejar PII en el historial de n8n.
- **Honorario de las citas creadas por el agente:** se guarda en 0 y el personal lo ajusta después.
- **Dirección del paciente:** si no la da, se guarda la de la sede (no la suya). Conviene que recepción la corrija.
- **Asistente interno:** implementado (ver 15.2). Límites: las proyecciones son lineales y con pocos meses de datos pueden desviarse; no hay retención automática de conversaciones (hoy se borran a mano); el asistente redacta con el LLM, así que la forma de la respuesta puede variar, pero las cifras salen del backend.
- **Panel de pausa:** disponible en el frontend (módulo "Agente WhatsApp", 23/11/2026) y en el admin de Django; ambos permiten pausar/reactivar cada hilo y, desde el 30/11/2026, apagar o encender el agente para toda la clínica con el interruptor global (`ConfiguracionAgente`). El panel del ERP además muestra las conversaciones y sus métricas de uso. Con el agente apagado los mensajes se guardan pero no se responde; la columna **Agente** muestra "Apagado (global)" para no confundirlo con una pausa por hilo, y las respuestas a recordatorios (deterministas, sin LLM) siguen funcionando.
- **Modelo:** `llama3.1:8b` a veces llama una herramienta innecesaria (por ejemplo `listar_sedes` al saludar o `cancelar_accion` ante un dolor). La respuesta final es correcta, pero gasta una llamada extra. Si molesta, filtrar por intención antes de darle tools. También tiende a rellenar huecos con datos inventados: por eso las guardas de Django son la defensa real, no el prompt.
- **Contexto:** los ejemplos son few-shot en `contexto.py`. No se usa `pgvector`: con decenas de casos no aporta y añade infraestructura. Si algún día hay cientos de políticas o preguntas frecuentes para recuperar, ahí sí conviene RAG con `pgvector`.
- **Git:** último commit `993fa06` (actualizando clínica). **Sin commitear:** cambios de seguridad/correo/tests listados antes, más el panel del agente (`api_agente/panel.py`, `api_agente/test_panel.py`, `api_agente/urls.py`, `frontend/src/api/agente.ts`, `frontend/src/paginas/AgenteWhatsApp.tsx`), la página de métricas (`frontend/src/api/analitica.ts`, `frontend/src/paginas/Metricas.tsx`), los archivos de despliegue (`backend/.dockerignore`, `backend/Dockerfile`, `infra/Caddyfile`, `infra/docker-compose.prod.yml`), `App.tsx`, `LayoutPrincipal.tsx` y este plan. `backend/.env` (no versionado) ya tiene Gmail y `WHISPER_DEVICE=cpu` en esta máquina. **Pendiente de commit al 29/11/2026:** recordatorios (`api_agente/recordatorios*.py`, migración `0005`, tests), página **Recordatorios** y cambios en compose de n8n (`infra/docker-compose.*.yml`, `infra/n8n/`), `backend/.env.example`, `infra/.env.example` y este plan.

### 15.5 Cómo probar el asistente interno

1. Con `runserver` en marcha, entrar al ERP con un usuario `admin` y abrir **Asistente IA** en el menú.
2. Preguntas útiles: `¿cuántas citas hay hoy?`, `¿cuántos pacientes se atendieron este mes?`, `citas por servicio de los últimos 30 días`.
3. Plan estratégico: `haz un plan estratégico: cuántas personas se atienden, proyección y qué tratamientos conviene impulsar`. Debe traer diagnóstico con cifras, proyección, tratamientos en crecimiento y recomendaciones.
4. Comprobar el aislamiento: con un usuario `recepcionista` no debe aparecer información de ingresos; con un `doctor`, solo sus propias citas.
5. Sin LLM disponible, el endpoint responde 503; si el modelo no redacta, la respuesta se arma con los datos de la consulta.
6. Si se cambió `asistente.py`, `estrategia.py` o `registros.py`, reiniciar `runserver` antes de probar.

### 15.6 Punto de retorno (próxima sesión)

**Estado al cierre del 30/11/2026:** suscripción SaaS en marcha (fases 1, 2 y gating de planes): planes, prueba automática, checkout alojado, webhooks firmados, activación/renovación/morosidad/cancelación, facturas, página **Suscripción**, catálogo real en sandbox, cambio de plan con prorrateo y crédito, **módulos/límites por plan aplicados en API y frontend** y **bloqueo de bajadas de plan con sedes/usuarios excedentes**. **Pendiente:** tareas Celery de expiración/dunning, validación de límites en el admin de Django y limpiar la organización actual que quedó con Básico y 2 sedes activas.

**Estado al cierre del 29/11/2026:** recordatorios automáticos de citas completos (modelo `RecordatorioCita`, migración `api_agente.0005` aplicada en producción, envío por Evolution, confirmación/negativa/reprogramación por WhatsApp, resumen diario al administrador, endpoints para n8n y panel **Recordatorios** en el frontend). n8n quedó añadido al compose de producción, con workflow importado y activo a las 16:00; el token de servicio `n8n-recordatorios` ya está cargado en la credencial Header Auth. Se envió un resumen real al administrador (`enviados: 1`) como prueba. **607 tests en verde.** Detalle en 15.2 y 15.4.

**Estado al cierre del 23/11/2026:** historia clínica y odontograma completos (odontograma animado con dentición permanente/temporal, colores por estado, detalle al clic, edición de odontogramas guardados y borrado de hallazgos, auditoría con `simple-history`); guardado corregido y migración `pacientes.0006` aplicada en la BD local. Agente: filtro de mensajes viejos al reiniciar (`vigencia.py`) y reintento de Whisper en CPU cuando la GPU falla por `cublas64_12.dll` (`WHISPER_DEVICE=cpu` en esta máquina). **Panel del agente en el frontend:** conversaciones, detalle descifrado, pausa/reactivación por hilo y métricas de uso (ver 15.2). **Página Métricas:** KPIs y gráficas de citas, atención e ingresos por rol y sede (ver 15.2). Correo real con Gmail configurado y verificado, con `probar_correo` y manejo de fallos de invitación. Seguridad: cookies/sesión endurecidas, `django-axes` probado (usuario+IP, `429` con `Retry-After`), test 2FA estable, auditoría de permisos por endpoint y validación doctor-sede en historia/odontograma. **505 tests en verde.**

**Primero, antes de seguir:**
1. Commitear los cambios pendientes del 23/11 (ver 15.4).
2. En cualquier máquina nueva, correr `manage.py migrate` (incluye `pacientes.0006`; sin ella, guardar historia/odontograma falla).
3. Reiniciar `runserver` (toma SMTP de Gmail, cookies/sesión y el nuevo login con `django-axes`) y el worker con `-Q default,audio`. `WHISPER_DEVICE=cpu` ya está en `backend/.env`.
4. Probar el flujo completo de invitación con un correo real: admin crea usuario → llega el enlace → el invitado define usuario/contraseña. Si el enlace se abre desde otro dispositivo, usar una `FRONTEND_URL` pública (ngrok/cloudflared) y añadirla a `DJANGO_CSRF_TRUSTED_ORIGINS`/`DJANGO_ALLOWED_HOSTS`.
5. Si el agente no recibe mensajes, revisar primero la sesión de WhatsApp de Evolution (instancia `open` pero sin eventos): reiniciar desde `/manager` o con `POST /instance/restart/luna-ia`, y confirmar que el hilo tenga `agente_activo` marcado.
6. Redis es obligatorio para el login: `django-axes` y la caché de Django lo usan. Si está apagado, levantar `docker compose -f infra/docker-compose.dev.yml up -d redis`.

**Incidencia 30/11/2026 (Evolution caída por puerto 8080 y agente global apagado):** al desplegar el interruptor global, el contenedor `evolution-api` quedó en `exited (255)` porque no pudo publicar `127.0.0.1:8080`: un `docker-proxy` huérfano (PID de host, apuntando a la IP de un contenedor anterior) seguía ocupando el puerto. Efecto: **ningún webhook llegaba a Django**, así que un número cuyo hilo se borró no reaparecía en el panel. Además `ConfiguracionAgente.activo` estaba en `False` (apagado desde el panel), por lo que el agente no habría respondido aunque llegaran mensajes. Borrar un hilo sí elimina su pausa: la fila desaparece y el siguiente mensaje crea una conversación nueva con `agente_activo=True` (test `NumeroBorradoTests`). Para recuperar Evolution: liberar el puerto (`sudo kill <PID del docker-proxy>` o reiniciar Docker) y `docker compose -f infra/docker-compose.prod.yml up -d evolution-api`; luego verificar que la instancia quede `open` y encender el agente en el panel.

**Incidencia 23/11/2026 (entorno, no código):** Evolution/Baileys dejó de entregar mensajes nuevos aunque la instancia figuraba `open`; su BD no registraba mensajes desde las 11:00. Se reinició la instancia y volvió a `open`. Los chats de prueba quedaron pausados (`agente_activo=False`), lo que también impide respuesta. El reinicio de la instancia no borra la sesión ni el webhook.

**Incidencia 24/11/2026 (webhooks en 400):** la BD de Evolution se recreó vacía y la instancia de WhatsApp se volvió a vincular con el nombre `Luna-ia-dev` (el env seguía en `luna-ia`). Peor: los 1.092 webhooks que Evolution envió a `http://backend:8000/api/agente/webhook/evolution/<secreto>/` respondían **400** porque `backend` no estaba en `DJANGO_ALLOWED_HOSTS` (Django rechaza el `Host` antes de llegar a la vista; con `DJANGO_DEBUG=True` la respuesta era una página de error de ~71 KB). Corregido en `backend/.env`: se añadió `backend` a `DJANGO_ALLOWED_HOSTS` y se puso `EVOLUTION_INSTANCE=Luna-ia-dev`; tras recrear `backend` y `worker`, la prueba desde el contenedor de Evolution devuelve `200`. Además, los eventos de historial/contactos superan `DATA_UPLOAD_MAX_MEMORY_SIZE` (2,5 MB) y Django los rechazaba con `RequestDataTooBig` (400) antes de entrar a la vista: `WebhookEvolutionView` ahora comprueba `CONTENT_LENGTH` y responde `200` descartando el cuerpo, con test en `api_agente.test_webhook`. Se probó `WEBHOOK_GLOBAL_WEBHOOK_BY_EVENTS=true`, pero Evolution añade `/<evento>` a la URL y el webhook da 404, así que quedó en `false`. Los mensajes del historial sincronizado se descartan por `vigencia` (solo se atienden mensajes nuevos) y 45 de los 52 hilos siguen pausados: hay que reactivarlos desde el panel del agente. Recomendado: poner `DJANGO_DEBUG=False` en producción (hoy sigue en `True`).

**LLM:** al 23/11 `backend/.env` apunta a OpenCode Go (`deepseek-v4.1-flash`). Si vuelve el 429 mensual, cambiar a Ollama local (`LLM_PROVIDER=ollama`, `LLM_BASE_URL=http://127.0.0.1:11434/v1`, `LLM_MODEL=llama3.1:8b`).

> **Nota 21/11/2026 — modelo gratuito:** `deepseek-v4.1-flash-free` **no** está incluido en el plan OpenCode Go; el endpoint `https://opencode.ai/inference/go/openai/v1` devuelve 400 (`isn't included in OpenCode Go`). Solo sirve `deepseek-v4.1-flash` (de pago). Además, el endpoint exige la cabecera `x-opencode-session` en cada petición.

**Siguiente según cronograma (S6, 19–25 nov):**
1. ~~Historia clínica + odontograma~~ — **hecho 23/11/2026** (ver 15.2). Falta probarlo manualmente en el navegador con datos reales y una nota de voz.
2. Endurecimiento de seguridad — **hecho 23/11/2026**: correo real, invitaciones con reversión, test 2FA estable, cookies/sesión seguras, HSTS/SSL, cabeceras, `django-axes` probado (usuario+IP, `429`/`Retry-After`) y auditoría de permisos por endpoint. Falta probar de punta a punta la recuperación de contraseña real y el reset de 2FA desde el admin.
3. Inventario (marcado como "deseable": posponer si aprieta el tiempo).
4. Menores: retención de conversaciones del asistente y revisión de `procesar_audio` en producción (el plan prevé cambiar Whisper por una API de STT). ~~Botón de pausa del agente en el frontend~~ — **hecho 23/11/2026** (módulo "Agente WhatsApp").
5. ~~Recordatorios automáticos de citas~~ — **hecho 29/11/2026** (ver 15.2): n8n + endpoints + confirmación por WhatsApp + resumen al administrador + panel en el ERP.

**Orden sugerido para la próxima sesión:**
1. `git add`/commit de todo lo pendiente y `manage.py test` (debe dar 505).
2. Abrir el ERP, verificar login con bloqueo de intentos, invitar un usuario a Gmail y aceptar la invitación.
3. Probar recuperación de contraseña real y reset de 2FA desde el admin.
4. Decidir si entra inventario o si se pasa directo a pruebas/demo de S7.

**Después (S7, 26 nov–5 dic):** pruebas integrales, corregir hallazgos, ensayo de demo y cierre documental (informe final, manual de usuario, capturas).

### 15.7 Documentación comercial y de monetización (02/12/2026)

- Nuevo documento [`informe-comercial-luna-ia.md`](informe-comercial-luna-ia.md) y su versión Word [`Informe-Comercial-LUNA-IA.docx`](Informe-Comercial-LUNA-IA.docx) (24 tablas, generada desde el Markdown): informe de respaldo para la presentación comercial y el informe académico. Cubre **tecnologías utilizadas** (stack por capa con versiones reales de `requirements.txt` y `package.json`), **arquitectura**, **12 diferenciadores frente al mercado** (agente de WhatsApp con notas de voz, asistente sin acceso a SQL, permisos que filtran lo que ve la IA, guardrails en código, recordatorios con confirmación, multi-sede, medición de costo de IA por organización, proveedor de LLM intercambiable, autoalojable, 2FA, auditoría), **monetización completa** (planes, precio por sedes, precio de fundador, implementación, add-ons, costos operativos, COGS y márgenes, escenarios de escala, punto de equilibrio, reglas comerciales), **riesgos con mitigación** y **proyección del primer año**.
- **Análisis de mercado (02/12/2026):** añadidas §4.3 (lo que la competencia sí tiene y LUNA-IA no: facturación SAR, RRHH, ortodoncia, portal del paciente), §5.14 (precios publicados de Molaris, CloudDent 360, DentalSoft HN, OdontoDrive, Dentalink, Clinic Cloud, Open Dental, Dentally y SMILE, con conversión a USD y dos estrategias de posicionamiento) y §5.15 (comparación función por función), más el Anexo C con las fuentes. **Hallazgo:** la competencia local en Honduras cobra $24–$146/mes para el mismo rango de sedes, así que los $329 de Clínica están 2,3–4,5× por encima. Se mantiene la recomendación por valor (reemplazo de recepción) con **piso comercial de $249** y revisión tras 3 ventas reales.
- **Precios aplicados (02/12/2026):** migración `suscripciones.0010_precios_estrategia_precio` — **escalera definitiva Básico $59 / Profesional $119 / Clínica $219** (anual 10× mensual: $590 / $1.190 / $2.190). Sustituye a `0009`, que había dejado $79 / $179 / $329. `crear_catalogo_paddle.CATALOGO` actualizado a los nuevos importes (incluye overrides GB/IE/AU escalados) y pruebas de `suscripciones` en verde (52 tests). Precios históricos: $49/$99/$149 (margen 64%/55%/41%) → $79/$179/$329 → escalera actual, con margen ~71% en los tres planes.
- **Decisión de posicionamiento (02/12/2026):** se adoptó la **estrategia A «competir en precio»** tras el estudio de mercado de §5.14. Obliga a: soporte acotado a 0,5/1,2/2,5 h por plan, onboarding mayormente autoservicio, sede adicional $39/mes, usuario adicional $8/mes e implementación reducida ($400 / $640+$160×sedes / $760+$160×sedes). Punto de equilibrio: ~17 clientes para un sueldo de $1.500. Revisión a los 6 meses.
- **Pendiente:** recrear el catálogo en Paddle con `python manage.py crear_catalogo_paddle --dry-run` y luego sin `--dry-run`, porque los `price_externo_*` guardados apuntan a los importes viejos. Los overrides por país se escalaron con el mismo factor que USD y conviene revisarlos antes de publicar en producción.
- **Infraestructura de producción definida:** VPS 2 núcleos (4 slices) / 8 GB / 160 GB SSD por ~$12/mes, más $18/mes de costo fijo total (snapshots, object storage, dominio). Recomendaciones asociadas: `WHISPER_MODEL=base` y `WHISPER_BEAM_SIZE=1` en producción (2 núcleos compartidos), documentos en S3/B2 en vez del disco del VPS y `pg_dump` diario fuera del host.
- **Otros precios del informe:** sede adicional **$59/mes**, usuario adicional **$12/mes**, implementación **$350 / ($730 + $220×sedes) / ($840 + $220×sedes)** y **+$450** por migración desde otro software. Todavía no existen campos en `Plan` para sede/usuario adicional ni para el alta: hoy son tarifas comerciales, no configuración del sistema.

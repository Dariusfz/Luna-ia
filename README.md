# LUNA-IA — ERP Clínico con IA

ERP para una clínica odontológica con 3 sedes, agente de IA en WhatsApp y asistente interno.
Proyecto académico (Sistemas Abiertos II) con intención comercial.

La fuente de verdad del proyecto es [`docs/PLAN.md`](docs/PLAN.md).

## Stack

- **Backend:** Django 5 + Django REST Framework + PostgreSQL 16 + Redis + Celery.
- **Frontend:** React + Vite + TypeScript + Ant Design 5.
- **IA:** LLM agnóstico compatible-OpenAI (Ollama en desarrollo, API en producción).
- **Infra local:** Docker Compose (PostgreSQL, Redis, MinIO y Mailpit).
- **WhatsApp:** Evolution API (dev) → Meta Cloud API (producción).

## Requisitos

- Git
- Docker Desktop (o Docker Engine + Compose)
- Python 3.12+
- Node.js 20.19+ / 22.12+ y npm
- Opcional: [Ollama](https://ollama.com/) con un modelo compatible (`qwen3:8b` por defecto)

## Puesta en marcha

### 1. Clonar el repositorio

```bash
git clone <URL_DEL_REPOSITORIO>
cd LUNA_IA
```

### 2. Levantar los servicios de infraestructura

Crear el archivo de credenciales a partir del ejemplo:

```powershell
# Windows
Copy-Item infra\.env.example infra\.env
```

```bash
# Linux / macOS
cp infra/.env.example infra/.env
```

Editar `infra/.env` y definir contraseñas propias (no se versiona; el compose no
arranca si falta alguna). Compose lo lee automáticamente por estar junto al
`docker-compose.dev.yml`.

```bash
docker compose -f infra/docker-compose.dev.yml up -d
```

Servicios disponibles:

| Servicio | URL |
|---|---|
| PostgreSQL | `127.0.0.1:5432` (BD `luna_ia`, usuario `luna`, contraseña en `infra/.env`) |
| Redis | `127.0.0.1:6379` |
| MinIO (API / consola) | `127.0.0.1:9000` / `http://127.0.0.1:9001` (credenciales en `infra/.env`) |
| Mailpit (correo de desarrollo) | `http://127.0.0.1:8025` |
| n8n (recordatorios) | `http://127.0.0.1:5678` |

### 3. Configurar y ejecutar el backend

```bash
cd backend
```

Crear el entorno virtual e instalar dependencias:

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Crear el archivo de entorno a partir del ejemplo:

```powershell
# Windows
Copy-Item .env.example .env
```

```bash
# Linux / macOS
cp .env.example .env
```

Generar los secretos y pegarlos en `backend/.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Luego aplicar migraciones y crear el usuario administrador:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

> Al iniciar sesión con un superusuario o con rol `admin`/`doctor`, el sistema pedirá
> configurar la autenticación de dos pasos (TOTP) con una app como Google Authenticator.

### 4. Ejecutar el frontend

En otra terminal:

```bash
cd frontend
npm install
npm run dev
```

Vite reenvía `/api` a `http://127.0.0.1:8000`, por lo que no hace falta configurar una URL de API.

## URLs de desarrollo

| Recurso | URL |
|---|---|
| Frontend | `http://localhost:5173` |
| API / Swagger | `http://127.0.0.1:8000/api/docs/` |
| Admin de Django | `http://127.0.0.1:8000/admin/` |
| Correo de desarrollo (Mailpit) | `http://127.0.0.1:8025` |
| n8n (recordatorios) | `http://127.0.0.1:5678` |

## Recordatorios automáticos (n8n)

n8n solo dispara el horario; Django arma el mensaje, lo envía por Evolution y
procesa la respuesta del paciente. El flujo está en
[`infra/n8n/recordatorios-luna-ia.json`](infra/n8n/recordatorios-luna-ia.json).

```bash
# 1) Token de servicio para n8n (se muestra una sola vez)
cd backend && python manage.py crear_token_agente n8n-recordatorios

# 2) n8n queda en 127.0.0.1:5678 (en un servidor, usar túnel SSH)
ssh -L 5678:127.0.0.1:5678 usuario@servidor

# 3) En n8n: importar el workflow y crear una credencial Header Auth
#    Name: Authorization
#    Value: Bearer <token>
```

En desarrollo, cambia la URL de los dos nodos HTTP del workflow a
`http://host.docker.internal:8000` (el backend corre en el host, no en Docker).
En producción ya apunta a `http://backend:8000`.

El workflow ejecuta cada día a las 16:00 (America/Tegucigalpa):

1. `POST /api/agente/recordatorios/enviar/` → recordatorios a las citas de mañana.
2. `POST /api/agente/recordatorios/resumen-admin/` → resumen de mañana al administrador.

También se puede hacer a mano desde el menú **Recordatorios** del ERP (solo el
administrador puede disparar los envíos): el botón **Enviar** de cada fila manda
solo esa cita y **Reenviar** repite uno ya enviado; **Enviar a todos los
pendientes** omite los que ya recibieron o respondieron. Variables: `RECORDATORIOS_WHATSAPP`,
`RECORDATORIOS_DIAS_ANTICIPACION` y `RECORDATORIOS_BOTONES` (ver
`backend/.env.example`). En producción con Meta Cloud API hace falta una
plantilla aprobada para mensajes iniciados por la clínica.

## Suscripción (cobro a la clínica con Paddle)

El ERP puede cobrar la suscripción mensual/anual a la clínica con tarjeta. Django nunca
recibe el número de tarjeta: el pago se completa en el checkout alojado de **Paddle**
(merchant of record, admite vendedores en Honduras) y la activación llega por webhook.

En desarrollo el proveedor por defecto es `manual`: la página **Suscripción** funciona,
pero no cobra. Para probar cobros reales sin dinero usa el **sandbox** de Paddle:

1. Crear la cuenta sandbox en `https://sandbox-vendors.paddle.com/signup`.
2. Generar una API key de sandbox (contiene `_sdbx`) y ponerla en `backend/.env`
   como `PASARELA_API_KEY`. La API key solo se usa desde el backend; no se
   expone al navegador ni se sube al repositorio.
3. Crear productos, precios, prueba de 7 días y overrides por país con:

```bash
python manage.py crear_catalogo_paddle --dry-run   # muestra los payloads
python manage.py crear_catalogo_paddle             # crea en Paddle y guarda los IDs
```

El comando es idempotente: omite los productos/precios que ya estén configurados
en `Plan.producto_externo_id`, `price_externo_mensual` y `price_externo_anual`.
Precios iniciales (ajustables en `CATALOGO` dentro del comando):

| Plan | USD/mes | USD/año | GBP/mes · año | EUR/mes · año | AUD/mes · año |
|---|---|---|---|---|---|
| Básico | 49 | 490 | 39 · 390 | 45 · 450 | 75 · 750 |
| Profesional | 99 | 990 | 79 · 790 | 89 · 890 | 149 · 1,490 |
| Clínica | 149 | 1,490 | 119 · 1,190 | 135 · 1,350 | 225 · 2,250 |

Los overrides aplican a Reino Unido (`GB`), Irlanda (`IE`) y Australia (`AU`).
Cada precio incluye `trial_period` de 7 días con método de pago obligatorio. Al
terminar, el comando imprime el mapeo `pro_...` / `pri_...` y actualiza los
planes del ERP; no hay que pegar IDs a mano.

El cobro se completa en la ruta pública **`/pagar`** con Paddle.js. Cada entorno
necesita además:

- **Client token** en `PASARELA_CLIENT_TOKEN` (empieza con `test_` en sandbox).
  Se crea en Developer Tools → Authentication o con `POST /client-tokens`.
- **Default payment link** en Paddle → Checkout → Checkout configuration,
  apuntando a `https://tu-dominio/pagar`. Sin esto Paddle rechaza crear
  transacciones. En sandbox se puede fijar por API con
  `PATCH /settings/checkout-url`.
- **Webhook** en Developer Tools → Notifications apuntando a
  `https://tu-dominio/api/suscripciones/webhooks/paddle/`, con los eventos de
  suscripción, `transaction.completed`, `transaction.payment_failed` y
  `adjustment.created`. El secreto (`pdl_ntfset_...`) va en
  `PASARELA_WEBHOOK_SECRET`.

En el sandbox actual ya están creados el catálogo, el client token, el default
payment link (`https://lunaia.lat/pagar`) y el webhook.

### Cambios de plan, cobro automático y crédito

Cuando la organización ya tiene una suscripción pagada, el botón de otro plan
**no crea un checkout nuevo**: hace `PATCH /subscriptions/{id}` sobre la misma
suscripción. El backend bloquea un segundo checkout (HTTP 409) para evitar dos
suscripciones cobrándose a la vez.

- **Mejora de plan:** Paddle calcula el prorrateo al minuto, descuenta los días
  no usados del plan actual y **cobra automáticamente a la tarjeta** la
  diferencia (`prorated_immediately`).
- **Bajada de plan:** si el crédito por los días no usados supera el cobro, el
  sobrante queda como **saldo a favor del cliente** en Paddle y se aplica solo a
  las próximas facturas. La página **Suscripción** muestra ese saldo.
- **Periodo de prueba:** Paddle no permite cobrar cambios durante el trial; el
  cambio se aplica con `do_not_bill` (sin cobro) y el primer pago ocurre al
  terminar la prueba.
- **Antes de confirmar**, el frontend muestra el desglose: cobro inmediato,
  crédito aplicado, crédito que queda a favor y próxima renovación.

El monto y el crédito los calcula Paddle; el ERP no hace aritmética de dinero.

### Módulos y límites por plan

Cada plan define qué módulos incluye (`Plan.modulos`) y cuántas sedes/usuarios
permite. El backend lo aplica con un middleware: si el módulo no está en el plan,
la API responde `403 modulo_no_incluido`; si la suscripción está vencida, solo
permite lectura. Los superusuarios de soporte no quedan limitados.

| Plan | Módulos incluidos | Sedes | Usuarios |
|---|---|---:|---:|
| Básico | Pacientes, agenda, historia, documentos, caja, WhatsApp | 1 | 5 |
| Profesional | Los anteriores + métricas, asistente IA y atenciones externas | 2 | 15 |
| Clínica | Todos + inventario | 3 | 40 |

Los límites se validan al crear sedes e invitaciones. El frontend oculta los
módulos no incluidos, bloquea las rutas directas y desactiva los botones cuando
se alcanzó el límite. Los módulos se editan en **Admin → Planes** con casillas.

**Bajada de plan:** el sistema **no borra ni desactiva** sedes o usuarios
automáticamente, para no perder datos clínicos. Si intentas bajar a un plan con
menos sedes/usuarios de los que ya tienes, el cambio se rechaza con
`409 limites_excedidos`. El frontend abre un modal con las sedes activas para que
elijas exactamente cuántas conservar; al confirmar, las demás se **desactivan**
(no se borran) y luego se aplica el cambio. Si el problema son usuarios, el modal
avisa y enlaza a Personal; no deja continuar hasta ajustarlos. La página
Suscripción muestra el uso actual (`2 / 1`) y un aviso con enlaces a
Sedes/Personal.

**Usuarios:** el contador incluye personal **activo** y **no superusuario**, más
invitaciones pendientes (no aceptadas, no canceladas y vigentes). En una
instalación de una sola organización también cuentan los usuarios activos sin
sede asignada, porque igual acceden a esa clínica. No cuentan los superusuarios
de soporte ni las cuentas inactivas.

**Reactivar también cuenta:** si una sede o un usuario están inactivos, no se
pueden volver a activar si el plan ya alcanzó su límite. La API responde `400`
con un mensaje claro y el formulario de Sede desactiva el interruptor “Activa”
cuando no hay cupo; en Personal, el botón “Activar” queda deshabilitado.

> **Soporte:** los superusuarios (`is_superuser=True`) ven todos los módulos y no
> tienen límites. Para probar el gating usá un usuario con rol `admin` que **no**
> sea superusuario; la página Suscripción muestra un aviso cuando la sesión es de
> soporte.

### Límites de IA por plan

| Plan | Tokens de IA al mes |
|---|---:|
| Básico | 2,000,000 |
| Profesional | 10,000,000 |
| Clínica | 25,000,000 |

El límite es un **pozo común por organización**: lo comparten el agente de WhatsApp,
el asistente interno y todos los usuarios. El costo real del proveedor es de
centavos por millón, así que el límite funciona como protección de uso, no como
fuente de margen. Se edita en **Admin → Planes**.

4. Exponer el backend con un túnel (`cloudflared tunnel --url http://127.0.0.1:8000`)
   y registrar el webhook en Paddle:
   `https://tu-tunel/api/suscripciones/webhooks/paddle/`.
5. Pagar desde el ERP con las tarjetas de prueba del sandbox (`4242 4242 4242 4242`,
   `4000 0038 0000 0446` para 3DS, `4000 0027 6000 3184` para probar un fallo de
   renovación). La activación debe verse en la página **Suscripción** en segundos.

Para producción: aprobar la cuenta en Paddle, recrear productos/precios en live,
configurar credenciales live con `PASARELA_MODO=produccion`, registrar el webhook del
dominio real y hacer un cobro pequeño de prueba.

## Variables de entorno

Todas las variables viven en `backend/.env` (no se versiona). Referencia completa:
[`backend/.env.example`](backend/.env.example).

Las credenciales de los contenedores viven en `infra/.env` (tampoco se versiona);
referencia: [`infra/.env.example`](infra/.env.example). `DATABASE_URL` en
`backend/.env` debe coincidir con `POSTGRES_USER`, `POSTGRES_PASSWORD` y
`POSTGRES_DB` de `infra/.env`.

| Variable | Descripción | Valor por defecto en desarrollo |
|---|---|---|
| `DJANGO_SECRET_KEY` | Clave secreta de Django | — (obligatoria) |
| `DJANGO_DEBUG` | Modo depuración | `True` |
| `DJANGO_ALLOWED_HOSTS` | Hosts permitidos (separados por coma) | `localhost,127.0.0.1` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Orígenes de confianza para CSRF | `http://localhost:5173,...` |
| `DATABASE_URL` | Conexión PostgreSQL | — (obligatoria; debe coincidir con `infra/.env`) |
| `REDIS_URL` | Redis para caché y Celery | `redis://127.0.0.1:6379/0` |
| `FRONTEND_URL` | Enlaces de invitación/recuperación | `http://localhost:5173` |
| `EMAIL_HOST` / `EMAIL_PORT` | SMTP saliente | Mailpit en `127.0.0.1:1025` |
| `EMAIL_USE_TLS` | STARTTLS del SMTP (puerto 587) | `False` |
| `EMAIL_USE_SSL` | SSL directo del SMTP (puerto 465) | `False` |
| `EMAIL_TIMEOUT` | Segundos de espera del SMTP | `15` |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | Credenciales SMTP | vacío |
| `DEFAULT_FROM_EMAIL` | Remitente de correos | `LUNA-IA <no-reply@luna-ia.local>` |
| `TOTP_ENCRYPTION_KEY` | Clave Fernet para cifrar secretos TOTP | derivada de `DJANGO_SECRET_KEY` en dev |
| `LLM_PROVIDER` | Proveedor del LLM | `ollama` |
| `LLM_BASE_URL` | Endpoint compatible-OpenAI | `http://127.0.0.1:11434/v1` |
| `LLM_API_KEY` | Clave del proveedor LLM | vacío en dev |
| `LLM_MODEL` | Modelo a usar | `qwen3:8b` |
| `RECORDATORIOS_WHATSAPP` | Activa los recordatorios de citas | `True` |
| `RECORDATORIOS_DIAS_ANTICIPACION` | Días de anticipación del recordatorio | `1` |
| `RECORDATORIOS_BOTONES` | Intenta botones nativos de WhatsApp | `False` |

### Correo real (Gmail u otro SMTP)

Mailpit solo **captura** correos en `http://127.0.0.1:8025`; no los entrega a Gmail ni a
ninguna bandeja. Para que las invitaciones y la recuperación de contraseña lleguen de
verdad, configura un SMTP en `backend/.env`. Ejemplo con Gmail (requiere verificación en
dos pasos y una [contraseña de aplicación](https://myaccount.google.com/apppasswords)):

```env
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_USE_SSL=False
EMAIL_HOST_USER=tu.cuenta@gmail.com
EMAIL_HOST_PASSWORD=abcd efgh ijkl mnop   # sin espacios
DEFAULT_FROM_EMAIL="LUNA-IA <tu.cuenta@gmail.com>"
FRONTEND_URL=http://localhost:5173
```

Comprobar el envío sin crear usuarios:

```bash
cd backend
python manage.py probar_correo destino@gmail.com
```

`FRONTEND_URL` debe ser una dirección que el destinatario pueda abrir: `localhost`
solo sirve si el correo se abre en la misma máquina. Para probar desde un teléfono usa
la URL de ngrok/cloudflared del frontend. En producción, usa el SMTP del dominio de la
clínica (o un proveedor transaccional como Resend/Brevo/SendGrid), no un Gmail personal;
Gmail limita los envíos diarios.

### Seguridad de sesión

Con `DJANGO_DEBUG=False` se activan automáticamente cookies `Secure`, redirección a HTTPS
y HSTS. La sesión expira por inactividad a las 8 horas. Si necesitas ajustarlo (demo sin
TLS o un dominio distinto), usa en `backend/.env`:

```env
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True
SESSION_COOKIE_AGE_SEGUNDOS=28800
SESSION_SAVE_EVERY_REQUEST=True
SECURE_SSL_REDIRECT=True
SECURE_HSTS_SECONDS=31536000
```

Detrás de Caddy/nginx el backend confía en `X-Forwarded-Proto`; asegúrate de que el proxy
lo envíe (Caddy lo hace por defecto).

El login usa `django-axes`: tras 5 intentos fallidos para el mismo usuario desde la misma
IP, la cuenta queda bloqueada 15 minutos y la API responde `429` con `Retry-After`. Un login
correcto reinicia el contador y el bloqueo no afecta a los demás usuarios de la red.

Para usar Ollama en local:

```bash
ollama pull qwen3:8b
```

## Estructura del repositorio

```
LUNA_IA/
├─ backend/   Django + DRF, apps por dominio y migraciones
├─ frontend/  React + Vite + TypeScript + Ant Design
├─ infra/     Docker Compose para desarrollo
├─ docs/      Plan del proyecto y documentación
└─ img/       Recursos gráficos
```

## Pruebas y verificación

```bash
# Backend (requiere PostgreSQL y Redis levantados)
cd backend
python manage.py test

# Frontend
cd frontend
npm run lint
npm run build
```

Exportar en la máquina de origen:

```powershell
New-Item -ItemType Directory -Force backups
docker exec luna-ia-dev-postgres-1 pg_dump -U luna -d luna_ia -Fc --no-owner --no-privileges -f /tmp/luna_ia.dump
docker cp luna-ia-dev-postgres-1:/tmp/luna_ia.dump .\backups\luna_ia.dump
```

Importar en la máquina de destino (con los servicios levantados):

```powershell
docker cp .\backups\luna_ia.dump luna-ia-dev-postgres-1:/tmp/luna_ia.dump
docker exec -it luna-ia-dev-postgres-1 pg_restore -U luna -d luna_ia --clean --if-exists --no-owner --no-privileges /tmp/luna_ia.dump
```

> Detén `python manage.py runserver` antes de importar para evitar conexiones abiertas.

Las contraseñas de los usuarios están hasheadas y no se pueden leer. Después de importar:

```powershell
# Permite que cada usuario configure su propio 2FA al entrar
docker exec -it luna-ia-dev-postgres-1 psql -U luna -d luna_ia -c "DELETE FROM users_dispositivotp; DELETE FROM users_codigorecuperacion;"

# Cambiar la contraseña de un usuario
cd backend
python manage.py changepassword <usuario>
```

Si prefieres conservar el 2FA existente, comparte también `TOTP_ENCRYPTION_KEY` de
`backend/.env` por el mismo canal privado.


## Publicar en GitHub

```bash
git init
git add .
git commit -m "chore: preparar repositorio para GitHub"
git branch -M main
git remote add origin <URL_DEL_REPOSITORIO>
git push -u origin main
```

Con GitHub CLI:

```bash
gh repo create LUNA_IA --private --source=. --remote=origin --push
```


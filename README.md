# AlTiro Servicios (Django)

Plataforma web en **Django 5** que conecta vecinos del Gran Concepción con maestros verificados en identidad, RUT (Módulo 11), antecedentes y licencia SEC vigente, sin comisiones ocultas.

## Estructura del proyecto

Se mantiene la arquitectura modular original de Django:

- `altiroWeb/`: configuración (`settings.py`, `urls.py`), carga de `.env` y middleware de vencimientos.
- `.vscode/settings.json`: gestor de entorno Python configurado (`ms-python.python:system`).
- `.github/workflows/ci.yml`: integración continua (`manage.py check`, validación de migraciones y tests).
- `accounts/`: perfiles por rol (`cliente`, `maestro`, `curador`, `admin_comercial`), curaduría, catálogo comercial y seguridad de cuenta.
- `catalog/`: comunas oficiales (`codigo_cut`), servicios (`requiere_sec`) y comando `seed`.
- `core/`: inicio, buzón privado por usuario autenticado (`/buzon-correos/`), backend `MailtrapAPIEmailBackend` (`core/mail_backends.py`) y 8 eventos de correo (`core/emails.py`).
- `join/`: postulación de maestros en 3 pasos (RUT, servicios, comunas, carné, antecedentes y SEC condicional).
- `logIn/`: inicio de sesión con bloqueo por intentos fallidos, registro restringido a cliente y recuperación/restablecimiento de contraseña.
- `lookMasters/`: búsqueda pública con filtros estrictos `AND`, ordenamiento explicado y sugerencias separadas.
- `masters/`: gestión de servicios/tarifas por maestro, ficha pública y comando `verificar_vencimientos`.
- `requests/`: solicitudes directas, reserva atómica de bloques, chat privado, acuerdo de precio final y evaluaciones únicas.
- `scheduling/`: disponibilidad horaria del maestro (calendario mensual de bloques y agenda semanal recurrente), con sus vistas, formularios, plantillas y comando `generar_bloques`.
- `audit/`: bitácora de auditoría.

## Configuración de Mailtrap (`altiroWeb/settings.py`)

El envío de correos se conecta directamente desde `altiroWeb/settings.py` usando Mailtrap API (o Mailtrap SMTP):

1. Copia `.env.example` a `.env`.
2. Completa `MAILTRAP_API_TOKEN` y `MAILTRAP_INBOX_ID` (o `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` para `sandbox.smtp.mailtrap.io:2525`).
3. Todos los correos se despachan a Mailtrap y quedan respaldados en `/buzon-correos/`.

## Instalación desde cero

```bash
python -m venv .venv
source .venv/bin/activate  # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed
python manage.py runserver
```

## Pruebas automatizadas

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

## Archivos estáticos en producción

Los archivos CSS, JavaScript e imágenes se sirven con WhiteNoise. Antes de iniciar
la aplicación en modo producción, genera el directorio estático:

```bash
python manage.py collectstatic --noinput
python manage.py runserver
```

Para probar el modo sin depuración, configura en `.env`:

```text
DJANGO_DEBUG="False"
DJANGO_ALLOWED_HOSTS="127.0.0.1,localhost"
```

## Despliegue en Vercel

El proyecto incluye `vercel.json`. Durante la compilación Vercel ejecuta las
migraciones y `collectstatic`; `/static/...` se sirve desde `staticfiles/`.
Conecta Neon al proyecto y configura estas variables en Production:

```text
DATABASE_URL="URL PostgreSQL proporcionada por Neon"
DJANGO_SECRET_KEY="una-clave-larga-y-secreta"
DJANGO_DEBUG="False"
DJANGO_ALLOWED_HOSTS=".vercel.app,tu-dominio.com"
```

La aplicación requiere una base PostgreSQL en Vercel y falla explícitamente si no
recibe `DATABASE_URL` o `POSTGRES_URL`; no usa SQLite efímero en producción. Para
importar un respaldo, primero comprueba que la base destino no tenga cuentas y
ejecuta `loaddata` manualmente una sola vez. No agregues `usuarios.json` al
repositorio: contiene datos de cuentas.

Desde la raíz del proyecto, el fixture `usuarios.json` se puede cargar excluyendo
los tipos de contenido, permisos y sesiones generados por Django:

```powershell
python manage.py loaddata --exclude=contenttypes.contenttype --exclude=auth.permission --exclude=sessions.session usuarios.json
```

## Cuentas de prueba (`manage.py seed`)

| Rol | Correo | Contraseña |
| --- | --- | --- |
| Cliente | `correo@gmail.com` | `1234` |
| Maestro | `carlos.maestro@gmail.com` | `1234` |
| Curador / Moderador | `moderador@altiro.local` | `AlTiro-moderador-123!` |
| Admin Comercial | `comercial@altiro.local` | `AlTiro-comercial-123!` |
| Maestro Demo SEC | `maestro@altiro.local` | `AlTiro-demo-123!` |
| Cliente Demo | `cliente@altiro.local` | `AlTiro-cliente-123!` |
| Postulante pendiente | `pedro.postulante@altiro.local` | `AlTiro-cliente-123!` |

## Disponibilidad del maestro (`scheduling/`)

- **Disponibilidad** (`/solicitudes/disponibilidad/`): calendario mensual; el maestro elige un día, ve sus bloques y agrega o quita horarios. No se aceptan horarios pasados ni solapados, y un bloque reservado no se puede quitar.
- **Agenda semanal** (`/solicitudes/disponibilidad/agenda-semanal/`): horarios recurrentes por día de la semana. Al guardar o activar uno se generan los bloques de las próximas cuatro semanas en hora `America/Santiago` (idempotente; descarta horas que no existen por el cambio de horario). Desactivar un horario no borra los bloques ya generados.
- Para extender el horizonte sin editar la agenda, ejecuta a diario (o prográmalo):

```bash
python manage.py generar_bloques
```

- Las acciones (crear/quitar bloque, crear/editar/activar/desactivar horario semanal) quedan en la bitácora `audit`.
- Los bloques libres alimentan la reserva en `requests` (crear solicitud) y los filtros de `lookMasters`; no cambiaron.

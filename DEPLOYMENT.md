# JDPROTEAM — Instalación y despliegue

Dos alternativas: Ubuntu en DigitalOcean con Gunicorn y Nginx, o Docker Compose con Nginx instalado en el host. Ambas requieren Python 3.12, dominio con DNS apuntando al servidor, HTTPS y almacenamiento persistente. No se ha ejecutado todavía un despliegue real.

## Preparación común

Copiar los archivos de este paquete a la raíz del repositorio. Aplicar los dos cambios de settings.py indicados en la conversación: DJANGO_DB_PATH y DJANGO_TRUST_PROXY. Clonar el repositorio en `/srv/jdproteam` con un usuario de despliegue sin privilegios de root. No copiar bases de datos de desarrollo ni secretos al repositorio. Abrir únicamente SSH, HTTP y HTTPS en el firewall, conservando el acceso SSH antes de activarlo.

Copiar `.env.example` a `.env`, ejecutar `chmod 600 .env`, sustituir el dominio y generar una clave con `python3 -c 'import secrets; print(secrets.token_urlsafe(64))'`. Guardar la clave de forma privada y persistente. No usar la clave de ejemplo. HSTS permanece a cero hasta comprobar HTTPS. El archivo usa valores simples sin espacios; Django no lee .env automáticamente.

## A. Ubuntu, Gunicorn y Nginx

Instalar Python 3.12 con venv, Git, Nginx y Certbot mediante los paquetes adecuados a la versión de Ubuntu. Desde `/srv/jdproteam`, como usuario de despliegue:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
set -a
. ./.env
set +a
mkdir -p data
chmod 700 data
export DJANGO_DB_PATH=/srv/jdproteam/data/db.sqlite3
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py tailwind build
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py audit_integrity
.venv/bin/python manage.py check --deploy
```

Añadir `DJANGO_DB_PATH=/srv/jdproteam/data/db.sqlite3` a `.env` para esta modalidad. El directorio data debe ser escribible por el usuario de despliegue. Los archivos estáticos deben ser legibles por Nginx.

Crear `/etc/systemd/system/jdproteam.service` (sustituir `deploy` por el usuario y grupo reales):

```ini
[Unit]
Description=JDPROTEAM
After=network.target
[Service]
User=deploy
Group=deploy
WorkingDirectory=/srv/jdproteam
EnvironmentFile=/srv/jdproteam/.env
ExecStart=/srv/jdproteam/.venv/bin/gunicorn base.wsgi:application --bind 127.0.0.1:8000 --workers 1 --threads 2 --access-logfile - --error-logfile -
Restart=on-failure
[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now jdproteam
sudo systemctl status jdproteam
```

## B. Docker Compose

Instalar Docker Engine y el complemento Compose para Ubuntu siguiendo la documentación oficial. Nginx y Certbot se ejecutan en el host, no dentro de Compose. No ejecutar simultáneamente la modalidad A en el puerto 8000.

```bash
docker compose config --quiet
docker compose build
docker compose run --rm web python manage.py migrate
docker compose run --rm web python manage.py createsuperuser
docker compose run --rm web python manage.py audit_integrity
docker compose run --rm web python manage.py check --deploy
docker compose up -d
mkdir -p staticfiles
docker compose cp web:/app/staticfiles/. ./staticfiles/
docker compose ps
```

El volumen `data` conserva el directorio completo de SQLite, incluidos archivos auxiliares. La imagen usa UID 10001; el volumen nuevo hereda los permisos del directorio de la imagen. Si se reutiliza un volumen, verificar sus permisos. Nunca ejecutar `docker compose down -v` salvo que se quiera borrar la base. Repetir la copia de estáticos tras cada actualización. El build de Tailwind utiliza el ejecutable gestionado por pytailwindcss; comprobar su disponibilidad en Linux y arquitectura elegida.

## HTTPS y Nginx (ambas modalidades)

Antes de activar nginx.conf, obtener el certificado para el dominio real. Por ejemplo, con DNS correcto y puerto 80 disponible, detener temporalmente Nginx y ejecutar `sudo certbot certonly --standalone -d DOMINIO_REAL`. Sustituir dominio y rutas de certificados en nginx.conf; instalarlo en `/etc/nginx/sites-available/jdproteam` y habilitarlo mediante enlace en sites-enabled. Comprobar que no hay otro virtual host conflictivo. Ejecutar `sudo nginx -t` y `sudo systemctl enable --now nginx` (recargar si ya estaba iniciado). Configurar renovación automática y un deploy hook que recargue Nginx; comprobar `sudo certbot renew --dry-run`. Si se usa renovación standalone, configurar también la liberación temporal del puerto 80 o migrar a webroot.

Gunicorn solo es accesible desde localhost en el host. Nginx sobrescribe X-Forwarded-Proto. Validar HTTPS, cookies seguras y ausencia de bucles antes de cambiar DJANGO_HSTS_SECONDS a 31536000 y reiniciar/recrear el servicio. Las advertencias HSTS preload/subdominios son deliberadas; no ignorar otras advertencias sin revisarlas.

## Copias de seguridad y restauración

Usar la API sqlite3.backup, no copiar una base activa directamente. En modalidad A, ejecutar como usuario de despliegue:

```bash
mkdir -p backups
chmod 700 backups
.venv/bin/python -c "import sqlite3,datetime; s=sqlite3.connect('data/db.sqlite3'); t=sqlite3.connect('backups/db-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'.sqlite3'); s.backup(t); assert t.execute('PRAGMA integrity_check').fetchone()==('ok',); t.close(); s.close()"
```

En Docker:

```bash
docker compose exec -T web python -c "import sqlite3; s=sqlite3.connect('/data/db.sqlite3'); t=sqlite3.connect('/tmp/backup.sqlite3'); s.backup(t); assert t.execute('PRAGMA integrity_check').fetchone()==('ok',); t.close(); s.close()"
mkdir -p backups
chmod 700 backups
docker compose cp web:/tmp/backup.sqlite3 "backups/db-$(date +%Y%m%d-%H%M%S).sqlite3"
docker compose exec -T web rm /tmp/backup.sqlite3
```

Proteger copias con permisos restrictivos y almacenamiento externo cifrado. Para restaurar, detener todos los procesos que usan la base, conservar copia del estado anterior y archivos auxiliares, verificar la copia elegida, sustituir la base y retirar archivos journal/WAL/SHM antiguos solo con todas las conexiones cerradas. Mantener propietario y permisos correctos. En Docker realizar la operación mediante un contenedor temporal con el volumen data montado. Ejecutar auditoría y comprobar migraciones antes de reabrir el servicio. Ensayar primero en un entorno separado.

## Validación final

Instalación limpia, pip check, migraciones, auditoría, tests y cobertura en entorno de prueba, check --deploy, HTTPS, login, estáticos, páginas de error con DEBUG=False, reinicio y persistencia, restauración de copia en entorno separado. Revisar logs (`journalctl -u jdproteam` o `docker compose logs web`). No usar seed_demo/reset_demo en producción. SQLite y un único proceso Gunicorn son una elección inicial conservadora; evaluar carga y bloqueos antes de escalar o migrar a PostgreSQL. Las versiones añadidas de Gunicorn y packaging son propuestas fijadas, pendientes de instalación y revisión de seguridad. No se ha validado la imagen ni la configuración Nginx en un servidor real.

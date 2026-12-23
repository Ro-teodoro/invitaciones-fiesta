# Invitaciones Fiesta

Plataforma web multiusuario para crear invitaciones digitales y administrar varias fiestas desde una sola cuenta. Cada organizador solo puede ver y modificar sus propios eventos e invitados.

## Funciones del MVP

- Registro, inicio y cierre de sesión.
- Creación y edición de múltiples fiestas por organizador.
- Invitación pública con RSVP abierto o invitaciones privadas con enlace único por invitado.
- Gestión de invitados, capacidad asignada y respuestas.
- Cuatro paletas y cuatro adornos seleccionables por evento.
- Almacenamiento SQLite y protección CSRF en formularios.

## Requisitos

- Python 3.10 o posterior.
- pip.

## Instalación local

```bash
git clone https://github.com/Ro-teodoro/invitaciones-fiesta.git
cd invitaciones-fiesta
python -m venv .venv
```

Activa el entorno virtual:

```bash
# macOS o Linux
source .venv/bin/activate

# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

Instala dependencias e inicia la aplicación:

```bash
python -m pip install -r requirements.txt
python app.py
```

Abre <http://127.0.0.1:5000>, crea una cuenta y agrega tu primera fiesta. La base de datos se crea automáticamente en `instance/invitaciones.sqlite3`.

Para desarrollo se genera una clave de sesión aleatoria al iniciar. Define `SECRET_KEY` con un valor persistente y privado en cualquier despliegue; también configura `COOKIE_SECURE=true` cuando el sitio se sirva mediante HTTPS. Por ejemplo, genera una clave con:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

`DATABASE_PATH` permite elegir otra ubicación para la base de datos. No publiques la clave secreta ni el contenido de `instance/`.

## Cómo funciona

1. Cada organizador crea una cuenta y administra sus fiestas desde el panel.
2. Cada fiesta tiene su propia página, detalles, modo de confirmación, paleta y adorno.
3. En modo **Público**, cualquier persona con el enlace de la fiesta puede enviar su RSVP. La respuesta recibe un enlace privado para actualizarla.
4. En modo **Privado**, la página general no es pública: el organizador agrega invitados y comparte con cada familia su enlace único. La respuesta respeta los lugares asignados.

La aplicación ofrece cuatro paletas (Rosa, Bosque, Cielo y Fiesta) y cuatro adornos (Flores, Globos, Estrellas y Confeti). Se pueden añadir opciones en los catálogos de `app.py` y sus ilustraciones en `static/decorations/`.

## Pruebas

```bash
python -m unittest -v
```

## Antes de publicar

Este repositorio es el punto de partida del producto. Antes de usarlo con eventos reales, configura HTTPS, una clave persistente, copias de seguridad, protección contra intentos repetidos de inicio de sesión y un servidor WSGI de producción. El registro está abierto en esta primera versión; aún no incluye verificación de correo, recuperación de contraseña ni invitación de colaboradores.

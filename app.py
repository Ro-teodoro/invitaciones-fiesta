import os
import re
import secrets
import sqlite3
import unicodedata
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


PALETTES = {
    "rosa": {
        "label": "Rosa",
        "background": "#fff5f5",
        "paper": "#fffdfb",
        "ink": "#493744",
        "muted": "#796b75",
        "accent": "#bd6681",
        "accent_dark": "#8f4059",
        "line": "#f0d9df",
    },
    "bosque": {
        "label": "Bosque",
        "background": "#f1f5ee",
        "paper": "#fffdf8",
        "ink": "#303e30",
        "muted": "#596653",
        "accent": "#58765c",
        "accent_dark": "#354b39",
        "line": "#d7ddcb",
    },
    "cielo": {
        "label": "Cielo",
        "background": "#eef6fa",
        "paper": "#fcfeff",
        "ink": "#2d424f",
        "muted": "#647986",
        "accent": "#4c8ca8",
        "accent_dark": "#32677f",
        "line": "#d5e7ee",
    },
    "fiesta": {
        "label": "Fiesta",
        "background": "#fff7e8",
        "paper": "#fffdf7",
        "ink": "#51402d",
        "muted": "#816c50",
        "accent": "#d17b32",
        "accent_dark": "#a75224",
        "line": "#f1dfbf",
    },
}

DECORATIONS = {
    "flores": {"label": "Flores", "asset": "flowers.svg"},
    "globos": {"label": "Globos", "asset": "balloons.svg"},
    "estrellas": {"label": "Estrellas", "asset": "stars.svg"},
    "confeti": {"label": "Confeti", "asset": "confetti.svg"},
}

EVENT_TYPES = {
    "cumpleanos": "Cumpleaños",
    "boda": "Boda",
    "graduacion": "Graduación",
    "reunion": "Reunión",
    "otro": "Otra celebración",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_date TEXT NOT NULL DEFAULT '',
    event_time TEXT NOT NULL DEFAULT '',
    venue TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    rsvp_mode TEXT NOT NULL CHECK (rsvp_mode IN ('publico', 'privado')),
    slug TEXT NOT NULL UNIQUE,
    palette TEXT NOT NULL,
    decoration TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS guests (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    max_guests INTEGER,
    confirmed_guests INTEGER NOT NULL DEFAULT 0,
    attending TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (attending IN ('pendiente', 'si', 'no')),
    token TEXT NOT NULL UNIQUE,
    response_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_owner ON events(owner_id);
CREATE INDEX IF NOT EXISTS idx_guests_event ON guests(event_id);
"""


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE_PATH=os.environ.get(
            "DATABASE_PATH", str(Path(app.instance_path) / "invitaciones.sqlite3")
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "").lower() == "true",
        MAX_CONTENT_LENGTH=1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    with app.app_context():
        get_db().executescript(SCHEMA)
        get_db().commit()

    @app.before_request
    def load_user():
        user_id = session.get("user_id")
        g.user = (
            get_db().execute("SELECT id, name, email FROM users WHERE id = ?", (user_id,)).fetchone()
            if user_id
            else None
        )

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.context_processor
    def template_helpers():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_urlsafe(32)
            return session["csrf_token"]

        return {
            "csrf_token": csrf_token,
            "event_types": EVENT_TYPES,
            "palettes": PALETTES,
            "decorations": DECORATIONS,
        }

    def require_csrf():
        expected = session.get("csrf_token", "")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            abort(400, description="La sesión del formulario venció. Vuelve a intentarlo.")

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Inicia sesión para continuar.", "info")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    def owned_event(event_id):
        event = get_db().execute(
            "SELECT * FROM events WHERE id = ? AND owner_id = ?",
            (event_id, g.user["id"]),
        ).fetchone()
        if event is None:
            abort(404)
        return event

    def event_values(form):
        values = {
            "name": form.get("name", "").strip(),
            "event_type": form.get("event_type", ""),
            "event_date": form.get("event_date", "").strip(),
            "event_time": form.get("event_time", "").strip(),
            "venue": form.get("venue", "").strip(),
            "address": form.get("address", "").strip(),
            "message": form.get("message", "").strip(),
            "rsvp_mode": form.get("rsvp_mode", ""),
            "palette": form.get("palette", ""),
            "decoration": form.get("decoration", ""),
        }
        limits = {
            "name": 120,
            "event_date": 40,
            "event_time": 40,
            "venue": 160,
            "address": 240,
            "message": 1000,
        }
        if not values["name"]:
            return values, "Escribe el nombre de la fiesta."
        if len(values["name"]) > limits["name"]:
            return values, "El nombre no puede superar 120 caracteres."
        for field, limit in limits.items():
            if len(values[field]) > limit:
                return values, f"El campo {field.replace('_', ' ')} es demasiado largo."
        if values["event_type"] not in EVENT_TYPES:
            return values, "Selecciona un tipo de fiesta válido."
        if values["rsvp_mode"] not in ("publico", "privado"):
            return values, "Selecciona una modalidad de confirmación válida."
        if values["palette"] not in PALETTES:
            return values, "Selecciona una paleta válida."
        if values["decoration"] not in DECORATIONS:
            return values, "Selecciona un adorno válido."
        return values, None

    def render_event_form(values, title, event_id=None, status=200):
        return (
            render_template(
                "event_form.html",
                values=values,
                page_title=title,
                event_id=event_id,
            ),
            status,
        )

    @app.route("/")
    def index():
        if g.user:
            return redirect(url_for("dashboard"))
        return redirect(url_for("login"))

    @app.route("/registro", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            require_csrf()
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            if not name or len(name) > 100:
                flash("Escribe tu nombre (máximo 100 caracteres).", "error")
            elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
                flash("Escribe un correo electrónico válido.", "error")
            elif len(password) < 12:
                flash("La contraseña debe tener al menos 12 caracteres.", "error")
            elif len(password) > 256:
                flash("La contraseña es demasiado larga.", "error")
            else:
                try:
                    cursor = get_db().execute(
                        "INSERT INTO users (name, email, password_hash, created_at) "
                        "VALUES (?, ?, ?, ?)",
                        (
                            name,
                            email,
                            generate_password_hash(password),
                            now_iso(),
                        ),
                    )
                    get_db().commit()
                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    flash("Tu cuenta está lista. Crea tu primera fiesta.", "success")
                    return redirect(url_for("dashboard"))
                except sqlite3.IntegrityError:
                    get_db().rollback()
                    flash("Ya existe una cuenta con ese correo.", "error")
        return render_template("register.html", page_title="Crear cuenta")

    @app.route("/iniciar-sesion", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            require_csrf()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = get_db().execute(
                "SELECT id, password_hash FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                flash("Sesión iniciada.", "success")
                return redirect(url_for("dashboard"))
            flash("El correo o la contraseña no son correctos.", "error")
        return render_template("login.html", page_title="Iniciar sesión")

    @app.post("/cerrar-sesion")
    @login_required
    def logout():
        require_csrf()
        session.clear()
        flash("Has cerrado sesión.", "info")
        return redirect(url_for("login"))

    @app.route("/fiestas")
    @login_required
    def dashboard():
        events = get_db().execute(
            """
            SELECT e.*,
                   COUNT(g.id) AS guest_count,
                   COALESCE(SUM(g.confirmed_guests), 0) AS confirmed_count
            FROM events e
            LEFT JOIN guests g ON g.event_id = e.id
            WHERE e.owner_id = ?
            GROUP BY e.id
            ORDER BY e.created_at DESC
            """,
            (g.user["id"],),
        ).fetchall()
        return render_template("dashboard.html", events=events, page_title="Mis fiestas")

    @app.route("/fiestas/nueva", methods=["GET", "POST"])
    @login_required
    def new_event():
        values = {
            "name": "",
            "event_type": "cumpleanos",
            "event_date": "",
            "event_time": "",
            "venue": "",
            "address": "",
            "message": "",
            "rsvp_mode": "privado",
            "palette": "rosa",
            "decoration": "flores",
        }
        if request.method == "POST":
            require_csrf()
            values, error = event_values(request.form)
            if error:
                flash(error, "error")
                return render_event_form(values, "Nueva fiesta", status=400)
            slug = f"{slugify(values['name'])}-{secrets.token_hex(3)}"
            cursor = get_db().execute(
                """
                INSERT INTO events (
                    owner_id, name, event_type, event_date, event_time, venue,
                    address, message, rsvp_mode, slug, palette, decoration, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    g.user["id"],
                    values["name"],
                    values["event_type"],
                    values["event_date"],
                    values["event_time"],
                    values["venue"],
                    values["address"],
                    values["message"],
                    values["rsvp_mode"],
                    slug,
                    values["palette"],
                    values["decoration"],
                    now_iso(),
                ),
            )
            get_db().commit()
            flash("Fiesta creada.", "success")
            return redirect(url_for("event_detail", event_id=cursor.lastrowid))
        return render_event_form(values, "Nueva fiesta")

    @app.route("/fiestas/<int:event_id>")
    @login_required
    def event_detail(event_id):
        event = owned_event(event_id)
        guests = get_db().execute(
            "SELECT * FROM guests WHERE event_id = ? ORDER BY created_at DESC, id DESC",
            (event_id,),
        ).fetchall()
        theme = PALETTES[event["palette"]]
        decoration = DECORATIONS[event["decoration"]]
        return render_template(
            "event_detail.html",
            event=event,
            guests=guests,
            theme=theme,
            decoration=decoration,
            page_title=event["name"],
        )

    @app.route("/fiestas/<int:event_id>/vista-previa")
    @login_required
    def preview_event(event_id):
        event = owned_event(event_id)
        return render_invitation(event, preview=True)

    @app.route("/fiestas/<int:event_id>/editar", methods=["GET", "POST"])
    @login_required
    def edit_event(event_id):
        event = owned_event(event_id)
        fields = (
            "name",
            "event_type",
            "event_date",
            "event_time",
            "venue",
            "address",
            "message",
            "rsvp_mode",
            "palette",
            "decoration",
        )
        values = {field: event[field] for field in fields}
        if request.method == "POST":
            require_csrf()
            values, error = event_values(request.form)
            if error:
                flash(error, "error")
                return render_event_form(
                    values, "Editar fiesta", event_id=event_id, status=400
                )
            get_db().execute(
                """
                UPDATE events
                SET name = ?, event_type = ?, event_date = ?, event_time = ?,
                    venue = ?, address = ?, message = ?, rsvp_mode = ?,
                    palette = ?, decoration = ?
                WHERE id = ? AND owner_id = ?
                """,
                (*values.values(), event_id, g.user["id"]),
            )
            get_db().commit()
            flash("Cambios guardados.", "success")
            return redirect(url_for("event_detail", event_id=event_id))
        return render_event_form(values, "Editar fiesta", event_id=event_id)

    @app.post("/fiestas/<int:event_id>/eliminar")
    @login_required
    def delete_event(event_id):
        require_csrf()
        owned_event(event_id)
        get_db().execute(
            "DELETE FROM events WHERE id = ? AND owner_id = ?",
            (event_id, g.user["id"]),
        )
        get_db().commit()
        flash("Fiesta eliminada.", "info")
        return redirect(url_for("dashboard"))

    @app.post("/fiestas/<int:event_id>/invitados")
    @login_required
    def add_guest(event_id):
        event = owned_event(event_id)
        require_csrf()
        name = request.form.get("name", "").strip()
        contact = request.form.get("contact", "").strip()
        try:
            max_guests = int(request.form.get("max_guests", "1"))
        except ValueError:
            max_guests = 0
        if not name or len(name) > 120:
            flash("El nombre es obligatorio y debe tener hasta 120 caracteres.", "error")
        elif len(contact) > 180:
            flash("El contacto no puede superar 180 caracteres.", "error")
        elif max_guests < 1 or max_guests > 50:
            flash("Los lugares asignados deben estar entre 1 y 50.", "error")
        else:
            get_db().execute(
                """
                INSERT INTO guests (
                    event_id, name, contact, max_guests, token, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    name,
                    contact,
                    max_guests,
                    secrets.token_urlsafe(24),
                    now_iso(),
                ),
            )
            get_db().commit()
            flash("Invitado agregado.", "success")
        return redirect(url_for("event_detail", event_id=event["id"]))

    @app.post("/fiestas/<int:event_id>/invitados/<int:guest_id>/eliminar")
    @login_required
    def delete_guest(event_id, guest_id):
        event = owned_event(event_id)
        require_csrf()
        cursor = get_db().execute(
            "DELETE FROM guests WHERE id = ? AND event_id = ?",
            (guest_id, event_id),
        )
        if cursor.rowcount == 0:
            abort(404)
        get_db().commit()
        flash("Invitado eliminado.", "info")
        return redirect(url_for("event_detail", event_id=event["id"]))

    @app.route("/i/<slug>", methods=["GET", "POST"])
    def invitation(slug):
        event = get_db().execute("SELECT * FROM events WHERE slug = ?", (slug,)).fetchone()
        if event is None:
            abort(404)
        if event["rsvp_mode"] == "privado":
            abort(404)
        if request.method == "POST":
            require_csrf()
            name = request.form.get("name", "").strip()
            contact = request.form.get("contact", "").strip()
            attending = request.form.get("attending", "")
            confirmed = parse_guest_count(request.form.get("confirmed_guests", "0"))
            message = request.form.get("message", "").strip()
            if not name or len(name) > 120 or len(contact) > 180 or len(message) > 500:
                flash("Revisa el nombre, contacto y mensaje; algún campo es demasiado largo.", "error")
            elif attending not in ("si", "no"):
                flash("Selecciona si asistirás.", "error")
            elif confirmed is None or (attending == "si" and not 1 <= confirmed <= 50):
                flash("Indica entre 1 y 50 asistentes.", "error")
            else:
                if attending == "no":
                    confirmed = 0
                token = secrets.token_urlsafe(24)
                cursor = get_db().execute(
                    """
                    INSERT INTO guests (
                        event_id, name, contact, max_guests, confirmed_guests,
                        attending, token, response_message, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["id"],
                        name,
                        contact,
                        50,
                        confirmed,
                        attending,
                        token,
                        message,
                        now_iso(),
                    ),
                )
                get_db().commit()
                return redirect(
                    url_for("invitation_response", slug=slug, token=token)
                )
            return render_invitation(event, public_form=True, status=400)
        return render_invitation(
            event, public_form=(event["rsvp_mode"] == "publico")
        )

    @app.route("/i/<slug>/<token>", methods=["GET", "POST"])
    def invitation_response(slug, token):
        event = get_db().execute("SELECT * FROM events WHERE slug = ?", (slug,)).fetchone()
        if event is None:
            abort(404)
        guest = get_db().execute(
            "SELECT * FROM guests WHERE event_id = ? AND token = ?",
            (event["id"], token),
        ).fetchone()
        if guest is None:
            abort(404)
        if request.method == "POST":
            require_csrf()
            attending = request.form.get("attending", "")
            confirmed = parse_guest_count(request.form.get("confirmed_guests", "0"))
            message = request.form.get("message", "").strip()
            max_guests = guest["max_guests"]
            if attending not in ("si", "no"):
                flash("Selecciona si asistirás.", "error")
            elif confirmed is None or len(message) > 500:
                flash("Revisa el número de asistentes y el mensaje.", "error")
            elif attending == "si" and (
                not 1 <= confirmed <= 50
                or (
                    event["rsvp_mode"] == "privado"
                    and confirmed > max_guests
                )
            ):
                flash("El número de asistentes supera los lugares permitidos.", "error")
            else:
                if attending == "no":
                    confirmed = 0
                get_db().execute(
                    """
                    UPDATE guests
                    SET attending = ?, confirmed_guests = ?, response_message = ?
                    WHERE id = ? AND event_id = ?
                    """,
                    (attending, confirmed, message, guest["id"], event["id"]),
                )
                get_db().commit()
                flash("Tu respuesta quedó guardada.", "success")
                return redirect(url_for("invitation_response", slug=slug, token=token))
            guest = get_db().execute(
                "SELECT * FROM guests WHERE id = ? AND event_id = ?",
                (guest["id"], event["id"]),
            ).fetchone()
            return render_invitation(
                event, guest=guest, public_form=False, status=400
            )
        return render_invitation(event, guest=guest, public_form=False)

    def render_invitation(event, guest=None, public_form=False, preview=False, status=200):
        return (
            render_template(
                "invitation.html",
                event=event,
                guest=guest,
                public_form=public_form,
                preview=preview,
                theme=PALETTES[event["palette"]],
                decoration=DECORATIONS[event["decoration"]],
                page_title=event["name"],
            ),
            status,
        )

    return app


def get_db():
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE_PATH"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        g.db = connection
    return g.db

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_guest_count(value):
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    return count if 0 <= count <= 50 else None


def slugify(value):
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")
    return slug[:48] or "fiesta"


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "").lower() == "true")

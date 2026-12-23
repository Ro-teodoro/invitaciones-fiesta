import tempfile
import unittest
from pathlib import Path

from app import create_app


class InvitationPlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production",
                "DATABASE_PATH": str(Path(self.temp.name) / "test.sqlite3"),
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def csrf(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, email="ana@example.test"):
        response = self.client.get("/registro")
        self.assertEqual(response.status_code, 200)
        return self.client.post(
            "/registro",
            data={
                "csrf_token": self.csrf(),
                "name": "Ana",
                "email": email,
                "password": "una-clave-segura-123",
            },
            follow_redirects=True,
        )

    def create_event(self, name="Fiesta de Ana", mode="privado"):
        return self.client.post(
            "/fiestas/nueva",
            data={
                "csrf_token": self.csrf(),
                "name": name,
                "event_type": "cumpleanos",
                "event_date": "12 de junio",
                "event_time": "16:00",
                "venue": "Jardín",
                "address": "",
                "message": "¡Te esperamos!",
                "rsvp_mode": mode,
                "palette": "bosque",
                "decoration": "globos",
            },
            follow_redirects=True,
        )

    def test_registration_login_and_multiple_events(self):
        response = self.register()
        self.assertIn("Mis fiestas".encode(), response.data)
        self.create_event("Primera fiesta")
        self.create_event("Segunda fiesta", "publico")
        response = self.client.get("/fiestas")
        self.assertIn("Primera fiesta".encode(), response.data)
        self.assertIn("Segunda fiesta".encode(), response.data)

        self.client.post(
            "/cerrar-sesion", data={"csrf_token": self.csrf()}, follow_redirects=True
        )
        response = self.client.post(
            "/iniciar-sesion",
            data={
                "csrf_token": self.csrf(),
                "email": "ana@example.test",
                "password": "una-clave-segura-123",
            },
            follow_redirects=True,
        )
        self.assertIn("Primera fiesta".encode(), response.data)

    def test_events_are_isolated_between_accounts(self):
        self.register()
        self.create_event()
        with self.app.app_context():
            from flask import current_app
            import sqlite3

            connection = sqlite3.connect(current_app.config["DATABASE_PATH"])
            slug = connection.execute("SELECT slug FROM events").fetchone()[0]
            event_id = connection.execute("SELECT id FROM events").fetchone()[0]
            connection.close()

        self.client.post(
            "/cerrar-sesion", data={"csrf_token": self.csrf()}, follow_redirects=True
        )
        self.client.post(
            "/registro",
            data={
                "csrf_token": self.csrf(),
                "name": "Beto",
                "email": "beto@example.test",
                "password": "otra-clave-segura-123",
            },
        )
        self.assertEqual(self.client.get(f"/fiestas/{event_id}").status_code, 404)
        self.assertEqual(
            self.client.get(f"/fiestas/{event_id}/vista-previa").status_code, 404
        )
        self.assertEqual(self.client.get(f"/i/{slug}").status_code, 404)

    def test_private_invitation_link_enforces_guest_limit(self):
        self.register()
        self.create_event()
        with self.app.app_context():
            import sqlite3
            from flask import current_app

            connection = sqlite3.connect(current_app.config["DATABASE_PATH"])
            connection.row_factory = sqlite3.Row
            event = connection.execute("SELECT id, slug FROM events").fetchone()
            connection.close()

        self.assertEqual(self.client.get(f"/i/{event['slug']}").status_code, 404)
        self.assertEqual(
            self.client.get(f"/fiestas/{event['id']}/vista-previa").status_code, 200
        )
        self.client.post(
            f"/fiestas/{event['id']}/invitados",
            data={
                "csrf_token": self.csrf(),
                "name": "Familia Sol",
                "contact": "",
                "max_guests": 2,
            },
        )
        with self.app.app_context():
            import sqlite3
            from flask import current_app

            connection = sqlite3.connect(current_app.config["DATABASE_PATH"])
            row = connection.execute("SELECT token FROM guests").fetchone()
            connection.close()
        token = row[0]
        invite_url = f"/i/{event['slug']}/{token}"
        self.assertEqual(self.client.get(invite_url).status_code, 200)
        response = self.client.post(
            invite_url,
            data={
                "csrf_token": self.csrf(),
                "attending": "si",
                "confirmed_guests": "3",
                "message": "",
            },
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            invite_url,
            data={
                "csrf_token": self.csrf(),
                "attending": "si",
                "confirmed_guests": "2",
                "message": "",
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_public_rsvp_creates_editable_response_and_csrf_is_required(self):
        self.register()
        self.create_event(mode="publico")
        with self.app.app_context():
            import sqlite3
            from flask import current_app

            connection = sqlite3.connect(current_app.config["DATABASE_PATH"])
            slug = connection.execute("SELECT slug FROM events").fetchone()[0]
            connection.close()

        response = self.client.post(
            f"/i/{slug}",
            data={"name": "Familia Luna", "attending": "si", "confirmed_guests": "2"},
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            f"/i/{slug}",
            data={
                "csrf_token": self.csrf(),
                "name": "Familia Luna",
                "attending": "si",
                "confirmed_guests": "2",
                "contact": "",
                "message": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        response_page = self.client.get(response.headers["Location"])
        self.assertIn("Familia Luna".encode(), response_page.data)
        self.assertIn(b"palette-bosque", response_page.data)
        self.assertIn(b"decorations/balloons.svg", response_page.data)


if __name__ == "__main__":
    unittest.main()

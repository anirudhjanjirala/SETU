"""Offline checks for the separate workspace shell and preserved voice entry point."""

import os
import sys
from pathlib import Path
import unittest

os.environ.setdefault("DATABASE_MODE", "local")
os.environ.setdefault("APP_ENV", "development")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from server.main import app


class WorkspacePanelTests(unittest.TestCase):
    def test_panel_routes_serve_the_same_independent_shell(self):
        with TestClient(app) as client:
            responses = [client.get(path) for path in (
                "/app", "/app/overview", "/app/contacts", "/app/contacts/example-id",
                "/app/companies", "/app/leads", "/app/deals", "/app/pipelines",
                "/app/tasks", "/app/settings",
                "/app/agents", "/app/agents/new", "/app/knowledge", "/app/playground",
            )]
            self.assertTrue(all(response.status_code == 200 for response in responses))
            self.assertTrue(all("workspace.js" in response.text for response in responses))
            self.assertTrue(all(response.text == responses[0].text for response in responses))

    def test_voice_home_and_public_config_remain_available(self):
        with TestClient(app) as client:
            home = client.get("/")
            config = client.get("/api/config")
            self.assertEqual(home.status_code, 200)
            self.assertIn('class="app" data-phase="ringing"', home.text)
            self.assertEqual(config.status_code, 200)
            self.assertEqual(config.json()["default_voice"], "te-in-csagent-5")


if __name__ == "__main__":
    unittest.main(verbosity=2)

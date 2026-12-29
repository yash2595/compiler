"""Demo student must always work; admin stays env-secured (v4.1.1)."""
import os

from app.seed import seed


def test_demo_student_works_even_with_env_passwords(client, monkeypatch):
    monkeypatch.setenv("CODEARENA_STUDENT_PASSWORD", "generated-secret-xyz")
    monkeypatch.setenv("CODEARENA_ADMIN_PASSWORD", "env-admin-secret-123")
    seed()  # seeding rotates hashes, as on live redeploy
    try:
        r = client.post("/api/auth/login", json={
            "identifier": "student@codearena.local", "password": "Student@123"})
        assert r.status_code == 200, r.text
        # generated student env password must NOT work
        r = client.post("/api/auth/login", json={
            "identifier": "student@codearena.local",
            "password": "generated-secret-xyz"})
        assert r.status_code in (400, 401), r.text
        # admin: demo password rejected, env password accepted
        r = client.post("/api/auth/login", json={
            "identifier": "admin@codearena.local", "password": "Admin@123"})
        assert r.status_code in (400, 401), r.text
        r = client.post("/api/auth/login", json={
            "identifier": "admin@codearena.local",
            "password": "env-admin-secret-123"})
        assert r.status_code == 200, r.text
    finally:
        monkeypatch.delenv("CODEARENA_ADMIN_PASSWORD", raising=False)
        monkeypatch.delenv("CODEARENA_STUDENT_PASSWORD", raising=False)
        seed()  # restore local defaults for other tests


def test_login_ui_has_no_admin_creds(client):
    js = client.get("/static/app.js").text
    assert "Admin@123" not in js
    assert "Try demo account" in js

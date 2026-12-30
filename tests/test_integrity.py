"""Integrity Engine v5: always-on proctoring, explainable score,
episode aggregation/escalation/decay, heartbeat anti-tamper, live
admin monitoring + actions, exportable report. Practice unaffected."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.integrity import band_for, recommendation, score_events
from app.main import app

UTC = timezone.utc
SUM_OK = "import sys\na,b=map(int,sys.stdin.read().split())\nprint(a+b)\n"
PRECHECK = {"camera": True, "mic": True, "fullscreen": True,
            "identity": True, "consent": True}


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _register(client, prefix="int"):
    suffix = uuid.uuid4().hex[:8]
    r = client.post("/api/auth/register", json={
        "username": f"{prefix}{suffix}",
        "email": f"{prefix}{suffix}@test.local",
        "password": "Password@123", "display_name": f"{prefix} {suffix}"})
    assert r.status_code == 201, r.text
    return r.json()["user"]


def _make_contest(admin_client, starts=-5, ends=60, **kw):
    now = datetime.now(UTC).replace(tzinfo=None)
    payload = {"title": "Integrity Contest",
               "slug": "integrity-" + uuid.uuid4().hex[:8],
               "description": "d",
               "starts_at": _fmt(now + timedelta(minutes=starts)),
               "ends_at": _fmt(now + timedelta(minutes=ends)),
               "penalty_minutes": 10, "freeze_minutes": 0,
               "problems": [{"slug": "sum-of-two", "points": 100}]}
    payload.update(kw)
    r = admin_client.post("/api/admin/contests", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["contest"]


def _join_consent(client, cid):
    assert client.post(f"/api/contests/{cid}/join").status_code == 200
    r = client.post(f"/api/contests/{cid}/proctor/consent",
                    json={"precheck": PRECHECK})
    assert r.status_code == 200, r.text
    return r.json()


def _event(client, cid, etype, detail=""):
    return client.post(f"/api/contests/{cid}/proctor/events",
                       json={"event_type": etype, "detail": detail})


def _submit(client, cid):
    return client.post(f"/api/contests/{cid}/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})


# -- score math (pure) --------------------------------------------------------

def _ev(etype, minutes_ago=0):
    at = datetime(2026, 12, 30, 12, 0) - timedelta(minutes=minutes_ago)
    return {"event_type": etype, "created_at": _fmt(at)}


NOW = datetime(2026, 12, 30, 12, 0)


def test_score_clean_and_single_event():
    assert score_events([], now=NOW)["score"] == 100
    r = score_events([_ev("tab_switch")], now=NOW)
    assert r["score"] == 88 and r["band"] == "Clean"
    assert r["episodes"][0]["points"] == 12
    assert "tab" in r["episodes"][0]["label"].lower()


def test_episode_aggregation_diminishing():
    # 5 tab switches inside 90s = ONE episode, surcharge capped.
    events = [{"event_type": "tab_switch",
               "created_at": _fmt(NOW - timedelta(seconds=s))}
              for s in (0, 10, 20, 30, 40)]
    r = score_events(events, now=NOW)
    assert r["warning_episodes"] == 1
    assert r["episodes"][0]["count"] == 5
    assert r["episodes"][0]["points"] == 12 * 2.0  # 1 + 0.25*4
    assert r["score"] == 76 and r["band"] == "Watch"


def test_repeat_episodes_escalate():
    events = [_ev("tab_switch", 30), _ev("tab_switch", 20),
              _ev("tab_switch", 10)]
    r = score_events(events, now=NOW, decay=False)
    pts = [e["points"] for e in r["episodes"]]
    assert pts == [12, 18, 24]           # 1x, 1.5x, 2x
    assert r["score"] == 46 and r["band"] == "Locked"


def test_decay_recovers_old_mistake():
    fresh = score_events([_ev("multiple_faces", 0)], now=NOW)
    old = score_events([_ev("multiple_faces", 90)], now=NOW)
    assert fresh["score"] == 82
    assert old["score"] > fresh["score"]  # 2 half-lives -> quarter points
    assert old["episodes"][0]["decay_factor"] == 0.25


def test_bands_and_recommendation():
    assert band_for(100) == "Clean" and band_for(85) == "Clean"
    assert band_for(84.9) == "Watch" and band_for(70) == "Watch"
    assert band_for(69.9) == "Flagged" and band_for(50) == "Flagged"
    assert band_for(49.9) == "Locked" and band_for(99, locked=True) == "Locked"
    assert "Clean" in recommendation(95, False, 0, 0)
    assert "similarity" in recommendation(95, False, 1, 0).lower()
    assert "Locked" in recommendation(40, True, 0, 5)


# -- always-on enforcement ------------------------------------------------------

def test_proctoring_cannot_be_disabled(admin_client):
    # Admin tries every weakening knob; server overrides all of them.
    contest = _make_contest(
        admin_client, proctoring_enabled=False, proctor_mode="monitor",
        proctor_camera_required=False, proctor_fullscreen_required=False,
        proctor_copy_paste="allow", proctor_max_warnings=7)
    cfg = contest["proctoring"]
    assert cfg["enabled"] is True and cfg["always_on"] is True
    assert cfg["mode"] == "enforce" and cfg["camera_required"] is True
    assert cfg["mic_required"] is True and cfg["identity_required"] is True
    assert cfg["fullscreen_required"] is True and cfg["copy_paste"] == "block"
    assert cfg["max_warnings"] == 7  # only tunable knob honoured
    nested = _make_contest(admin_client, proctoring={
        "enabled": False, "mode": "monitor", "max_warnings": 2,
        "camera_required": False, "copy_paste": "allow"})
    assert nested["proctoring"]["enabled"] is True
    assert nested["proctoring"]["mode"] == "enforce"
    assert nested["proctoring"]["max_warnings"] == 2
    plain = _make_contest(admin_client)
    assert plain["proctoring"]["enabled"] is True


def test_precheck_mandatory_no_pass_no_entry(admin_client, client):
    contest = _make_contest(admin_client)
    _register(client)
    client.post(f"/api/contests/{contest['id']}/join")
    # No consent at all -> submit blocked.
    r = _submit(client, contest["id"])
    assert r.status_code == 403 and "pre-check" in r.json()["detail"]
    # Partial precheck -> 422 naming what is missing.
    for missing in ("camera", "mic", "fullscreen", "identity", "consent"):
        pre = {**PRECHECK, missing: False}
        r = client.post(f"/api/contests/{contest['id']}/proctor/consent",
                        json={"precheck": pre})
        assert r.status_code == 422 and missing in r.json()["detail"]
    body = _join_consent(client, contest["id"])
    assert body["consented"] is True and body["integrity_score"] == 100
    assert body["band"] == "Clean" and body["heartbeat_nonce"]
    r = _submit(client, contest["id"])
    assert r.status_code == 200 and r.json()["verdict"] == "Accepted"


def test_score_drops_and_autolock_by_episodes(admin_client, client):
    contest = _make_contest(admin_client, proctor_max_warnings=3)
    _register(client)
    _join_consent(client, contest["id"])
    body = _event(client, contest["id"], "tab_switch").json()
    assert body["integrity_score"] == 88 and body["locked"] is False
    assert body["score_breakdown"][0]["event_type"] == "tab_switch"
    # Same-type burst inside episode window does not add episodes.
    body = _event(client, contest["id"], "tab_switch").json()
    assert body["warning_episodes"] == 1
    _event(client, contest["id"], "paste")          # blocked, heavy
    body = _event(client, contest["id"], "multiple_faces").json()
    assert body["warning_episodes"] == 3
    assert body["locked"] is True and body["band"] == "Locked"
    assert "Warning limit" in body["lock_reason"] or \
        "Integrity score" in body["lock_reason"]
    assert _submit(client, contest["id"]).status_code == 403
    status = client.get(
        f"/api/contests/{contest['id']}/proctor/status").json()
    assert status["locked"] is True and status["score_breakdown"]


def test_new_signal_types_accepted(admin_client, client):
    contest = _make_contest(admin_client, proctor_max_warnings=20)
    _register(client)
    _join_consent(client, contest["id"])
    for etype in ("face_away", "gaze_away", "voice_detected", "loud_noise",
                  "mic_off", "print_attempt", "screenshot_attempt",
                  "window_resize", "split_screen", "typing_burst",
                  "inhuman_typing", "code_chunk", "vm_hint"):
        r = _event(client, contest["id"], etype)
        assert r.status_code == 200, (etype, r.text)
        assert r.json()["label"]
    assert _event(client, contest["id"], "opened_chatgpt").status_code == 422


# -- heartbeat anti-tamper ------------------------------------------------------

def test_heartbeat_nonce_seq_and_messages(admin_client, client):
    contest = _make_contest(admin_client, proctor_max_warnings=20)
    user = _register(client)
    body = _join_consent(client, contest["id"])
    nonce = body["heartbeat_nonce"]
    url = f"/api/contests/{contest['id']}/proctor/heartbeat"
    r = client.post(url, json={"seq": 1, "nonce": nonce,
                               "current_problem": "sum-of-two",
                               "signals": {"camera": True, "mic": True,
                                           "fullscreen": True}})
    assert r.status_code == 200, r.text
    hb = r.json()
    assert hb["tamper_events"] == [] and hb["next_nonce"] != nonce
    assert hb["current_problem"] == "sum-of-two"
    # Replay of the old nonce is flagged.
    r = client.post(url, json={"seq": 2, "nonce": nonce})
    assert "nonce_mismatch" in r.json()["tamper_events"]
    nonce2 = r.json()["next_nonce"]
    # Sequence jump is flagged.
    r = client.post(url, json={"seq": 9, "nonce": nonce2})
    assert "seq_gap" in r.json()["tamper_events"]
    nonce3 = r.json()["next_nonce"]
    # Clock skew is flagged.
    skewed = _fmt(datetime.now(UTC).replace(tzinfo=None)
                  - timedelta(minutes=30))
    r = client.post(url, json={"seq": 10, "nonce": nonce3,
                               "client_ts": skewed})
    assert "clock_skew" in r.json()["tamper_events"]
    # Admin message arrives on next heartbeat, then is marked seen.
    admin_client.post(
        f"/api/admin/contests/{contest['id']}/proctor/{user['id']}/action",
        json={"action": "message", "body": "Face the camera please."})
    nonce4 = r.json()["next_nonce"]
    r = client.post(url, json={"seq": 11, "nonce": nonce4})
    msgs = r.json()["messages"]
    assert msgs and msgs[0]["body"] == "Face the camera please."
    r = client.post(url, json={"seq": 12, "nonce": r.json()["next_nonce"]})
    assert r.json()["messages"] == []


def test_heartbeat_gap_flagged(admin_client, client):
    contest = _make_contest(admin_client, proctor_max_warnings=20)
    _register(client)
    body = _join_consent(client, contest["id"])
    url = f"/api/contests/{contest['id']}/proctor/heartbeat"
    r = client.post(url, json={"seq": 1, "nonce": body["heartbeat_nonce"]})
    nonce = r.json()["next_nonce"]
    from app import db
    old = _fmt(datetime.now(UTC).replace(tzinfo=None)
               - timedelta(seconds=200))
    with db.connect() as conn:
        conn.execute("UPDATE proctor_sessions SET last_heartbeat_at = ?"
                     " WHERE contest_id = ?", (old, contest["id"]))
    r = client.post(url, json={"seq": 2, "nonce": nonce})
    assert "heartbeat_gap" in r.json()["tamper_events"]
    assert r.json()["integrity_score"] < 100


# -- admin live monitoring + actions + export -----------------------------------

def test_admin_live_actions_and_export(admin_client, client, student_client):
    contest = _make_contest(admin_client, proctor_max_warnings=20)
    user = _register(client, "live")
    _join_consent(client, contest["id"])
    _event(client, contest["id"], "tab_switch")
    _event(client, contest["id"], "voice_detected")
    _submit(client, contest["id"])

    live_url = f"/api/admin/contests/{contest['id']}/integrity-live"
    assert student_client.get(live_url).status_code == 403
    with TestClient(app) as anon:
        assert anon.get(live_url).status_code == 401
    live = admin_client.get(live_url).json()
    me = [s for s in live["students"] if s["user_id"] == user["id"]][0]
    assert me["integrity_score"] == 80 and me["band"] == "Watch"
    assert me["solved"] == 1 and me["last_event"]["event_type"] in (
        "voice_detected", "tab_switch")
    assert live["summary"]["watch"] >= 1

    action = f"/api/admin/contests/{contest['id']}/proctor/{user['id']}/action"
    r = admin_client.post(action, json={"action": "warn",
                                        "body": "Last warning."})
    assert r.status_code == 200
    assert r.json()["integrity_score"] == 70  # admin_warning -10
    r = admin_client.post(action, json={"action": "lock",
                                        "body": "Locked by admin."})
    assert r.json()["locked"] is True
    assert _submit(client, contest["id"]).status_code == 403
    r = admin_client.post(action, json={"action": "unlock"})
    assert r.json()["locked"] is False
    assert _submit(client, contest["id"]).status_code == 200

    report = admin_client.get(
        f"/api/admin/contests/{contest['id']}/proctor-report").json()
    me = [s for s in report["students"] if s["user_id"] == user["id"]][0]
    assert me["score_breakdown"] and me["recommendation"]
    assert me["typing_summary"]["paste"] == 0

    csv_r = admin_client.get(
        f"/api/admin/contests/{contest['id']}/integrity-report?format=csv")
    assert csv_r.status_code == 200
    assert "integrity_score" in csv_r.text
    assert user["username"] in csv_r.text
    json_r = admin_client.get(
        f"/api/admin/contests/{contest['id']}/integrity-report").json()
    assert json_r["students"]


def test_practice_never_proctored(client):
    _register(client)
    r = client.post("/api/submit", json={
        "problem_slug": "sum-of-two", "language": "python", "code": SUM_OK})
    assert r.status_code == 200 and r.json()["verdict"] == "Accepted"

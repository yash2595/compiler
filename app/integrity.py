"""CodeArena Integrity Engine (v5).

Proctoring is FIXED and always-on for every contest: there is no admin
toggle to disable it, no monitor-only mode, no camera-optional path.
Practice (non-contest) solving is never proctored.

This module is the explainable scoring core. It is pure and
deterministic: given the recorded events it computes a 0-100 integrity
score where every lost point traces to a named episode, so an admin
(and the student) can see exactly *why* the score is what it is.

Scoring model
-------------
* Each event type has a base weight (points).
* Events of the same type within EPISODE_WINDOW_SECONDS collapse into
  one episode; extra events inside the episode add a diminishing
  surcharge instead of full weight (a flapping tab is one incident,
  not ten).
* Repeat episodes of the same type escalate: 1x, 1.5x, 2x, 2.5x...
  (the third tab-switch is worse than the first).
* Old episodes decay with a 45-minute half-life while the contest is
  live, so a single early mistake does not brand a student forever.
  A lock, once applied, is sticky and never decays away.
* Bands: >=85 Clean, 70-84 Watch, 50-69 Flagged, <50 Locked.
  Auto-lock also fires when warning episodes reach the contest's
  max_warnings (the only knob an admin may tune).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

EPISODE_WINDOW_SECONDS = 90
DECAY_HALF_LIFE_MINUTES = 45.0
LOCK_SCORE = 50.0

# Base weight per event type. 0 = informational only.
EVENT_WEIGHTS: dict[str, float] = {
    # session / info
    "consent": 0, "heartbeat": 0, "precheck_passed": 0,
    "identity_verified": 0, "admin_message": 0, "precheck_failed": 2,
    # presence
    "face_missing": 8, "multiple_faces": 18, "face_away": 6,
    "gaze_away": 5, "camera_off": 15, "mic_off": 10,
    "voice_detected": 8, "loud_noise": 6,
    # window / environment
    "tab_switch": 12, "window_blur": 6, "fullscreen_exit": 10,
    "multi_monitor": 10, "window_resize": 4, "split_screen": 8,
    "idle": 4, "vm_hint": 10,
    # clipboard / capture
    "copy": 6, "paste": 14, "cut": 8, "right_click": 4,
    "devtools_shortcut": 16, "print_attempt": 10,
    "screenshot_attempt": 12,
    # typing behaviour (AI-paste signatures)
    "typing_burst": 10, "inhuman_typing": 12, "code_chunk": 14,
    # anti-tamper
    "heartbeat_gap": 15, "seq_gap": 10, "clock_skew": 8,
    "nonce_mismatch": 16,
    # admin
    "admin_warning": 10,
}

EVENT_LABELS: dict[str, str] = {
    "tab_switch": "Switched away from the contest tab",
    "window_blur": "Contest window lost focus",
    "fullscreen_exit": "Left fullscreen",
    "copy": "Copy attempt (blocked)", "paste": "Paste attempt (blocked)",
    "cut": "Cut attempt (blocked)", "right_click": "Right-click attempt",
    "devtools_shortcut": "Developer-tools shortcut",
    "print_attempt": "Print attempt",
    "screenshot_attempt": "Screenshot shortcut",
    "idle": "No activity for a long stretch",
    "face_missing": "Face not visible on camera",
    "multiple_faces": "More than one face on camera",
    "face_away": "Face turned away from screen",
    "gaze_away": "Looking away from screen (sustained)",
    "camera_off": "Camera turned off / track ended",
    "mic_off": "Microphone turned off / track ended",
    "voice_detected": "Voice detected near the microphone",
    "loud_noise": "Loud noise near the microphone",
    "multi_monitor": "Second display detected",
    "window_resize": "Contest window resized",
    "split_screen": "Window shrunk to split-screen size",
    "vm_hint": "Virtual-machine / automation hints detected",
    "typing_burst": "Code appeared in a paste-like burst",
    "inhuman_typing": "Typing faster than humanly plausible",
    "code_chunk": "Large code chunk appeared at once",
    "heartbeat_gap": "Proctoring heartbeat stopped (client tampered?)",
    "seq_gap": "Proctoring event sequence gap",
    "clock_skew": "Device clock differs from server clock",
    "nonce_mismatch": "Heartbeat replay / nonce mismatch",
    "admin_warning": "Warning issued by admin",
    "precheck_failed": "Pre-check attempt failed",
    "consent": "Proctoring consent recorded",
    "heartbeat": "Heartbeat", "precheck_passed": "Pre-check passed",
    "identity_verified": "Identity snapshot captured on device",
    "admin_message": "Message from admin",
}

ALL_EVENT_TYPES = tuple(EVENT_WEIGHTS.keys())
INFO_EVENTS = {t for t, w in EVENT_WEIGHTS.items() if w == 0}


def severity(event_type: str) -> str:
    return "warning" if EVENT_WEIGHTS.get(event_type, 0) >= 4 else "info"


def band_for(score: float, locked: bool = False) -> str:
    if locked or score < LOCK_SCORE:
        return "Locked"
    if score >= 85:
        return "Clean"
    if score >= 70:
        return "Watch"
    return "Flagged"


def _parse(ts: Any) -> datetime | None:
    if isinstance(ts, datetime):
        return ts
    if not ts:
        return None
    try:
        return datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def score_events(events: Iterable[dict], now: datetime | None = None,
                 decay: bool = True) -> dict:
    """Compute the explainable integrity score from recorded events.

    events: dicts with event_type + created_at (server time string).
    Returns score, band, total deduction and the episode breakdown.
    """
    rows = []
    for e in events:
        etype = e.get("event_type", "")
        weight = EVENT_WEIGHTS.get(etype, 0)
        if weight <= 0:
            continue
        at = _parse(e.get("created_at"))
        rows.append((at or datetime.min, etype, weight, e))
    rows.sort(key=lambda r: r[0])

    # Group into episodes: same type, gaps <= window.
    episodes: list[dict] = []
    open_ep: dict[str, dict] = {}
    for at, etype, weight, _e in rows:
        ep = open_ep.get(etype)
        if ep and (at - ep["_last"]).total_seconds() <= EPISODE_WINDOW_SECONDS:
            ep["count"] += 1
            ep["_last"] = at
            ep["last_at"] = at.strftime("%Y-%m-%d %H:%M:%S")
        else:
            ep = {"event_type": etype, "label": EVENT_LABELS.get(etype, etype),
                  "count": 1, "_first": at, "_last": at,
                  "first_at": at.strftime("%Y-%m-%d %H:%M:%S"),
                  "last_at": at.strftime("%Y-%m-%d %H:%M:%S"),
                  "base_weight": weight}
            episodes.append(ep)
            open_ep[etype] = ep

    # Escalation per repeat episode + diminishing in-episode surcharge
    # + age decay.
    seen: dict[str, int] = {}
    total = 0.0
    for ep in episodes:
        seen[ep["event_type"]] = seen.get(ep["event_type"], 0) + 1
        repeat = seen[ep["event_type"]]
        escalation = 1.0 + 0.5 * (repeat - 1)
        surcharge = 1.0 + 0.25 * min(ep["count"] - 1, 4)
        points = ep["base_weight"] * escalation * surcharge
        decay_factor = 1.0
        if decay and now is not None:
            age_min = max(0.0, (now - ep["_last"]).total_seconds() / 60.0)
            decay_factor = 0.5 ** (age_min / DECAY_HALF_LIFE_MINUTES)
        ep["repeat_index"] = repeat
        ep["escalation"] = round(escalation, 2)
        ep["decay_factor"] = round(decay_factor, 3)
        ep["points"] = round(points * decay_factor, 2)
        ep["points_before_decay"] = round(points, 2)
        total += ep["points"]
        del ep["_first"], ep["_last"]

    score = max(0.0, min(100.0, 100.0 - total))
    warning_episodes = len(episodes)
    return {
        "score": round(score, 1),
        "band": band_for(score),
        "total_deduction": round(total, 2),
        "warning_episodes": warning_episodes,
        "episodes": episodes,
    }


def recommendation(score: float, locked: bool, similarity_flags: int,
                   warning_episodes: int) -> str:
    if locked:
        return "Locked during contest — review evidence before any result."
    if similarity_flags > 0 and score < 85:
        return "Flagged: proctoring signals + code similarity. Manual review."
    if similarity_flags > 0:
        return "Code similarity flag — manual review of both solutions."
    if score >= 85:
        return "Clean. No action needed."
    if score >= 70:
        return "Watch: minor signals, likely innocent. Spot-check timeline."
    return "Flagged: repeated signals. Manual review recommended."

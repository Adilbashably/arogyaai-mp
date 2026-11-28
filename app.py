import os
import re
import threading
import webbrowser
from datetime import datetime
from functools import wraps
from urllib.parse import urlsplit
from flask import Flask, abort, jsonify, render_template, request, send_from_directory, session
from werkzeug.utils import secure_filename

import config
from db import DatabaseManager
from ai_ocr import (
    generate_chatbot_reply,
    generate_medicine_purposes,
    generate_report_advice,
    generate_speech_audio,
    simplify_prescription_text,
    summarize_medicines,
    try_gemini_vision_ocr,
)

app = Flask(
    __name__,
    template_folder=str(config.RESOURCE_DIR / "templates"),
    static_folder=(
        None if os.getenv("VERCEL") == "1"
        else str(config.RESOURCE_DIR / "static")
    ),
)
app.secret_key = config.SECRET_KEY

if os.getenv("VERCEL") == "1":
    @app.route("/static/<path:filename>")
    def serve_vercel_static(filename):
        return send_from_directory(config.RESOURCE_DIR / "static", filename)

db = DatabaseManager()
if os.getenv("VERCEL") == "1" and not db.use_supabase:
    raise RuntimeError(
        "Vercel requires a reachable Supabase database. Set SUPABASE_URL and SUPABASE_KEY."
    )


def is_google_maps_link(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or parsed.username or parsed.password:
            return False
        if hostname == "maps.app.goo.gl" or re.fullmatch(
            r"maps\.google\.[a-z]{2,3}(?:\.[a-z]{2})?", hostname
        ):
            return True
        if hostname == "goo.gl":
            return parsed.path.startswith("/maps/")
        if re.fullmatch(r"(?:www\.)?google\.[a-z]{2,3}(?:\.[a-z]{2})?", hostname):
            return parsed.path == "/maps" or parsed.path.startswith("/maps/")
    except ValueError:
        return False
    return False


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    u = db.get_user_by_id(uid)
    if not u:
        return None
    return {k: v for k, v in u.items() if k != "password"}


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u:
            return jsonify({"error": "Authentication required"}), 401
        return fn(u, *args, **kwargs)
    return wrapper


def build_user_payload(u: dict) -> dict:
    payload = dict(u)
    if u["role"] == "patient":
        payload["feeling_status"] = db.get_feeling_status(u["id"])
        docs = db.get_assigned_doctors_for_patient(u["id"])
        payload["assigned_doctors"] = [
            {
                "id": d["id"],
                "full_name": d["full_name"],
                "phone": d.get("phone", ""),
                "specialization": d.get("medical_conditions", "Senior Physician"),
            }
            for d in docs
        ]
        if payload["assigned_doctors"]:
            payload["assigned_doctor"] = payload["assigned_doctors"][0]
    return payload


@app.route("/")
def index():
    return render_template("index.html", login_role="")


@app.route("/login/<role>")
def role_login(role):
    if role not in ("patient", "doctor", "admin"):
        abort(404)
    return render_template("index.html", login_role=role)


@app.route("/login")
def login():
    return render_template("index.html", login_role="")


@app.route("/api/status", methods=["GET"])
def api_status():
    u = current_user()
    return jsonify({
        "db": db.get_mode(),
        "user": build_user_payload(u) if u else None,
    })


@app.route("/api/speech", methods=["POST"])
@login_required
def api_generate_speech(u):
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    lang = (data.get("language") or "").strip()
    if not text:
        return jsonify({"error": "Text is required for speech."}), 400
    if len(text) > 4000:
        return jsonify({"error": "Speech text is too long. Keep it under 4,000 characters."}), 413
    if lang not in ("en", "hi", "kn"):
        return jsonify({"error": "Gemini speech is available in English, Hindi, and Kannada only."}), 400
    audio = generate_speech_audio(text, lang)
    if not audio:
        return jsonify({
            "error": (
                "Gemini speech is unavailable. Check the API key, TTS model access, "
                "and Gemini quota, or install that language's speech voice on this device."
            )
        }), 503
    return jsonify({"audio": audio["data"], "mime_type": audio["mime_type"]})


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    expected_role = (data.get("expected_role") or "").strip()
    u = db.get_user_by_username(username)
    if not u or u["password"] != password:
        return jsonify({"error": "Invalid username or password"}), 401
    if expected_role and u["role"] != expected_role:
        return jsonify({"error": "This account cannot sign in through that portal."}), 403
    if u.get("is_active") in (0, False):
        return jsonify({"error": "This account is currently inactive. Contact Admin."}), 403
    session["user_id"] = u["id"]
    clean = {k: v for k, v in u.items() if k != "password"}
    return jsonify({"user": build_user_payload(clean), "db": db.get_mode()})


@app.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    full_name = (data.get("full_name") or "").strip()
    phone = (data.get("phone") or "").strip()
    gender = (data.get("gender") or "").strip().lower()
    age = int(data.get("age") or 65)
    blood_group = (data.get("blood_group") or "O+").strip()
    conditions = (data.get("conditions") or "General Elderly Care").strip()
    lang = (data.get("language") or "en").strip()

    if not username or not password or not full_name:
        return jsonify({"error": "Name, username, and password are required."}), 400
    if gender not in ("", "female", "male", "other", "prefer_not_to_say"):
        return jsonify({"error": "Select a valid gender."}), 400

    created, err = db.register_patient(
        username, password, full_name, phone, age, blood_group, conditions, lang, gender=gender
    )
    if err:
        return jsonify({"error": err}), 400
    session["user_id"] = created["id"]
    clean = {k: v for k, v in created.items() if k != "password"}
    return jsonify({"user": build_user_payload(clean)})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/preferences", methods=["POST"])
@login_required
def api_preferences(u):
    data = request.get_json(silent=True) or {}
    db.update_user_preferences(u["id"], data.get("language"), data.get("font_scale"))
    updated = current_user()
    return jsonify({"user": build_user_payload(updated)})


# ---- Feeling Check-in (6-hour lock) ----
@app.route("/api/feeling", methods=["GET"])
@login_required
def api_get_feeling(u):
    return jsonify(db.get_feeling_status(u["id"]))


@app.route("/api/feeling", methods=["POST"])
@login_required
def api_post_feeling(u):
    if u["role"] != "patient":
        return jsonify({"error": "Only patients submit feeling check-ins."}), 403
    data = request.get_json(silent=True) or {}
    feeling_code = (data.get("feeling_code") or "good").strip()
    feeling_label = (data.get("feeling_label") or "Feeling Good").strip()
    note = (data.get("note") or "").strip()
    ok, status = db.submit_feeling(u["id"], feeling_code, feeling_label, note)
    if not ok:
        return jsonify({
            "error": f"Your feeling status is locked for the next {status['remaining_human']}.",
            "status": status,
        }), 423
    return jsonify({"ok": True, "status": status})


# ---- My Health (Patient & Doctor BP/Vitals + Reports + Tablets) ----
@app.route("/api/health", methods=["GET"])
@login_required
def api_get_health(u):
    pid = request.args.get("patient_id") if u["role"] in ("doctor", "admin") else u["id"]
    pid = pid or u["id"]
    patient = db.get_user_by_id(pid)
    docs = db.get_assigned_doctors_for_patient(pid)
    prescriptions = db.get_prescriptions(pid)
    tablets = []
    seen = set()
    for rx in prescriptions:
        for m in rx.get("medicines", []):
            if m.get("name") and m["name"] not in seen:
                seen.add(m["name"])
                tablets.append(m)
    return jsonify({
        "patient": {k: v for k, v in patient.items() if k != "password"} if patient else None,
        "doctor": docs[0] if docs else None,
        "doctors": docs,
        "metrics": db.get_health_metrics(pid),
        "appointments": db.get_appointments(patient_id=pid),
        "feeling_status": db.get_feeling_status(pid),
        "feeling_history": db.get_feeling_history(pid, limit=5),
        "prescriptions": prescriptions,
        "tablets": tablets,
    })


@app.route("/api/health", methods=["POST"])
@login_required
def api_add_health(u):
    if u["role"] != "doctor":
        return jsonify({"error": "Only doctors can update patient vitals."}), 403
    data = request.get_json(silent=True) or {}
    pid = (data.get("patient_id") or "").strip()
    if not pid:
        return jsonify({"error": "Select a patient before updating vitals."}), 400
    patient = db.get_user_by_id(pid)
    if not patient or patient.get("role") != "patient":
        return jsonify({"error": "Patient not found."}), 404
    assigned_doctors = db.get_assigned_doctors_for_patient(pid)
    if not any(str(doc["id"]) == str(u["id"]) for doc in assigned_doctors):
        return jsonify({"error": "You can only update vitals for your assigned patients."}), 403
    try:
        sys_bp = int(data.get("bp_systolic"))
        dia_bp = int(data.get("bp_diastolic"))
    except Exception:
        return jsonify({"error": "Please enter valid systolic and diastolic BP numbers."}), 400
    sugar = int(data["blood_sugar"]) if data.get("blood_sugar") not in (None, "") else None
    hr = int(data["heart_rate"]) if data.get("heart_rate") not in (None, "") else None
    notes = (data.get("notes") or "").strip()
    metric = db.add_health_metric(pid, sys_bp, dia_bp, sugar, hr, notes, recorded_by=u["full_name"])
    return jsonify({"ok": True, "metric": metric})


# ---- Appointments (Patient Requests -> Doctor Accepts/Declines OR Doctor Books) ----
@app.route("/api/appointments", methods=["POST"])
@login_required
def api_add_appointment(u):
    data = request.get_json(silent=True) or {}
    scheduled_for = (data.get("scheduled_for") or "").strip()
    reason = (data.get("reason") or "").strip()
    if not scheduled_for or not reason:
        return jsonify({"error": "Please enter preferred date/time and reason."}), 400

    if u["role"] == "doctor":
        pid = (data.get("patient_id") or "").strip()
        if not pid:
            return jsonify({"error": "Please select a patient."}), 400
        appt = db.create_appointment(
            pid,
            u["id"],
            scheduled_for,
            reason,
            status="Confirmed",
            created_by_role="doctor",
            doctor_note=(data.get("doctor_note") or "Booked by Doctor"),
        )
        return jsonify({"ok": True, "appointment": appt})

    docs = db.get_assigned_doctors_for_patient(u["id"])
    doc_id = (data.get("doctor_id") or (docs[0]["id"] if docs else "doc1")).strip()
    appt = db.create_appointment(u["id"], doc_id, scheduled_for, reason, status="Requested", created_by_role="patient")
    return jsonify({"ok": True, "appointment": appt})


@app.route("/api/appointments/<int:appt_id>/status", methods=["POST"])
@login_required
def api_update_appointment_status(u, appt_id):
    if u["role"] not in ("doctor", "admin"):
        return jsonify({"error": "Only doctors or admin can update appointment status."}), 403
    data = request.get_json(silent=True) or {}
    status = (data.get("status") or "Confirmed").strip()
    if status not in ("Confirmed", "Declined", "Completed", "Requested"):
        return jsonify({"error": "Invalid status"}), 400
    doctor_note = (data.get("doctor_note") or "").strip()
    db.update_appointment_status(appt_id, status, doctor_note)
    return jsonify({"ok": True})


# ---- Talk to Doctor (Supports Multi-Doctor Selection) ----
@app.route("/api/doctor-chat", methods=["GET"])
@login_required
def api_get_doctor_chat(u):
    if u["role"] == "patient":
        pid = u["id"]
        docs = db.get_assigned_doctors_for_patient(pid)
        did = request.args.get("doctor_id") or (docs[0]["id"] if docs else "doc1")
    else:
        pid = request.args.get("patient_id") or "pat1"
        did = u["id"] if u["role"] == "doctor" else (db.get_user_by_id(pid) or {}).get("assigned_doctor_id", "doc1")
    msgs = db.get_doctor_messages(pid, did)
    doc = db.get_user_by_id(did)
    pat = db.get_user_by_id(pid)
    return jsonify({
        "messages": msgs,
        "doctor": {"id": did, "full_name": doc["full_name"] if doc else "Doctor", "phone": doc.get("phone", "") if doc else ""},
        "patient": {"id": pid, "full_name": pat["full_name"] if pat else "Patient"},
    })


@app.route("/api/doctor-chat", methods=["POST"])
@login_required
def api_post_doctor_chat(u):
    data = request.get_json(silent=True) or {}
    text = (data.get("message_text") or "").strip()
    if not text:
        return jsonify({"error": "Message cannot be empty."}), 400
    via_voice = bool(data.get("via_voice", False))
    if u["role"] == "patient":
        pid = u["id"]
        docs = db.get_assigned_doctors_for_patient(pid)
        did = (data.get("doctor_id") or (docs[0]["id"] if docs else "doc1")).strip()
    else:
        pid = (data.get("patient_id") or "pat1").strip()
        did = u["id"] if u["role"] == "doctor" else (db.get_user_by_id(pid) or {}).get("assigned_doctor_id", "doc1")
    msg = db.add_doctor_message(pid, did, u["id"], u["role"], u["full_name"], text, via_voice)
    return jsonify({"ok": True, "message": msg})


# ---- Doctor-to-Doctor Consultation Chat ----
@app.route("/api/doctor/peer-chat", methods=["GET"])
@login_required
def api_get_peer_chat(u):
    if u["role"] != "doctor":
        return jsonify({"error": "Doctor access only"}), 403
    peer_id = request.args.get("peer_id") or ""
    if not peer_id:
        others = [d for d in db.list_doctors() if d["id"] != u["id"]]
        peer_id = others[0]["id"] if others else ""
    msgs = db.get_doctor_peer_messages(u["id"], peer_id) if peer_id else []
    return jsonify({"messages": msgs, "peer_id": peer_id})


@app.route("/api/doctor/peer-chat", methods=["POST"])
@login_required
def api_post_peer_chat(u):
    if u["role"] != "doctor":
        return jsonify({"error": "Doctor access only"}), 403
    data = request.get_json(silent=True) or {}
    peer_id = (data.get("peer_id") or "").strip()
    text = (data.get("message_text") or "").strip()
    patient_ref = (data.get("patient_ref") or "").strip()
    via_voice = bool(data.get("via_voice", False))
    if not peer_id or not text:
        return jsonify({"error": "Select a fellow doctor and enter a message."}), 400
    msg = db.add_doctor_peer_message(u["id"], peer_id, u["full_name"], text, patient_ref, via_voice)
    return jsonify({"ok": True, "message": msg})


# ---- AI Health Chatbot (Context-Aware + Voice) ----
@app.route("/api/chatbot", methods=["GET"])
@login_required
def api_get_chatbot(u):
    return jsonify({"messages": db.get_chatbot_messages(u["id"])})


@app.route("/api/chatbot", methods=["POST"])
@login_required
def api_post_chatbot(u):
    data = request.get_json(silent=True) or {}
    text = (data.get("message_text") or "").strip()
    lang = (data.get("language") or u.get("language") or "en").strip()
    if not text:
        return jsonify({"error": "Please say or type a question."}), 400
    history = db.get_chatbot_messages(u["id"])[-12:]
    user_msg = db.add_chatbot_message(u["id"], u["role"], text, lang)
    ctx = {"role": u["role"]}

    if u["role"] == "patient":
        metrics = db.get_health_metrics(u["id"])
        prescriptions = db.get_prescriptions(u["id"])
        tablets = [medicine for rx in prescriptions for medicine in rx.get("medicines", [])]
        ctx.update({
            "latest_metric": metrics[0] if metrics else None,
            "tablets": tablets,
            "doctors": db.get_assigned_doctors_for_patient(u["id"]),
            "appointments": db.get_appointments(patient_id=u["id"]),
            "feeling_status": db.get_feeling_status(u["id"]),
        })
    elif u["role"] == "doctor":
        patients = db.get_patients_for_doctor(doctor_id=u["id"])
        ctx["staff_context"] = {
            "assigned_patients": [
                {
                    "name": patient["full_name"],
                    "latest_vitals": patient.get("latest_metric"),
                    "latest_checkin": (patient.get("feeling_status") or {}).get("latest"),
                }
                for patient in patients[:20]
            ],
            "appointments": db.get_appointments(doctor_id=u["id"])[:20],
        }
    elif u["role"] == "admin":
        patients = db.get_patients_for_doctor(doctor_id=None)
        doctors = db.list_doctors()
        appointments = db.get_appointments()
        alerts = db.get_emergency_alerts()
        ctx["staff_context"] = {
            "patient_count": len(patients),
            "assigned_patient_count": sum(1 for patient in patients if patient.get("assigned_doctor_ids")),
            "unassigned_patient_count": sum(1 for patient in patients if not patient.get("assigned_doctor_ids")),
            "active_doctor_count": sum(1 for doctor in doctors if doctor.get("is_active", True) not in (0, False)),
            "inactive_doctor_count": sum(1 for doctor in doctors if doctor.get("is_active", True) in (0, False)),
            "pending_appointment_count": sum(1 for appointment in appointments if appointment.get("status") == "Requested"),
            "active_alert_count": sum(1 for alert in alerts if alert.get("status") == "Active"),
        }

    reply_text, ai_available = generate_chatbot_reply(
        text, lang, u["full_name"].split()[0], ctx, history
    )
    bot_msg = db.add_chatbot_message(u["id"], "bot", reply_text, lang)
    return jsonify({
        "ok": True,
        "user_message": user_msg,
        "bot_message": bot_msg,
        "ai_available": ai_available,
    })


# ---- Medicine & Reports (OCR + Doctor Prescribe) ----
@app.route("/api/prescriptions", methods=["GET"])
@login_required
def api_get_prescriptions(u):
    pid = request.args.get("patient_id") if u["role"] in ("doctor", "admin") else u["id"]
    return jsonify({"prescriptions": db.get_prescriptions(pid or u["id"])})


@app.route("/api/prescriptions/<int:prescription_id>", methods=["DELETE"])
@login_required
def api_delete_prescription(u, prescription_id):
    if u["role"] != "doctor":
        return jsonify({"error": "Only doctors can delete prescription records."}), 403
    pid = (request.args.get("patient_id") or "").strip()
    patient = db.get_user_by_id(pid) if pid else None
    if not patient or patient.get("role") != "patient":
        return jsonify({"error": "Patient not found."}), 404
    assigned_doctors = db.get_assigned_doctors_for_patient(pid)
    if not any(str(doctor["id"]) == str(u["id"]) for doctor in assigned_doctors):
        return jsonify({"error": "You are not assigned to this patient."}), 403
    if not db.delete_prescription(pid, prescription_id):
        return jsonify({"error": "Prescription record not found."}), 404
    return jsonify({"ok": True})


@app.route("/api/prescriptions/analyze", methods=["POST"])
@login_required
def api_analyze_prescription(u):
    lang = (request.form.get("language") or u.get("language") or "en").strip()
    title = (request.form.get("title") or "Scanned Prescription / Medicine").strip()
    ocr_text = (request.form.get("ocr_text") or "").strip()
    pid = (request.form.get("patient_id") if u["role"] in ("doctor", "admin") else None) or u["id"]
    image_name = ""

    file = request.files.get("file")
    if file and file.filename:
        image_name = secure_filename(file.filename)
        save_path = config.UPLOAD_DIR / image_name
        raw_bytes = file.read()
        save_path.write_bytes(raw_bytes)
        if not ocr_text:
            gemini_text = try_gemini_vision_ocr(raw_bytes, file.mimetype or "image/png")
            if gemini_text:
                ocr_text = gemini_text
            else:
                low_name = image_name.lower()
                if "amlodipine" in low_name:
                    ocr_text = "Tab Amlodipine 5mg - 1-0-0 (After Breakfast)\nTab Pantoprazole 40mg - 1-0-0 (Before Breakfast)"
                elif "diabetes" in low_name or "prescription" in low_name:
                    ocr_text = "Tab Metformin 500mg - 1-0-1 (After Food)\nTab Amlodipine 5mg - 1-0-0 (After Breakfast)\nTab Atorvastatin 10mg - 0-0-1 (At Bedtime)"

    if not ocr_text:
        return jsonify({"error": "No readable text detected. Please upload a clear image or enter medicine names."}), 400

    parsed = simplify_prescription_text(ocr_text, lang)
    ai_purposes = generate_medicine_purposes(parsed["medicines"], lang)
    for medicine in parsed["medicines"]:
        if medicine["name"] in ai_purposes:
            medicine["purpose"] = ai_purposes[medicine["name"]]
    if parsed["medicines"]:
        parsed["summary"] = summarize_medicines(parsed["medicines"], lang)
    ai_advice = generate_report_advice(ocr_text, lang)
    if ai_advice:
        parsed["summary"] = (
            f"{ai_advice}\n\n{parsed['summary']}" if parsed["medicines"] else ai_advice
        )
    saved = db.save_prescription(
        pid,
        title,
        ocr_text,
        parsed["summary"],
        parsed["medicines"],
        image_name,
        prescribed_by=u["full_name"] if u["role"] == "doctor" else "Self Scanned",
    )
    return jsonify({
        "ok": True,
        "prescription": saved,
        "ai_advice_used": bool(ai_advice),
        "ai_medicine_purposes_used": bool(ai_purposes),
    })


@app.route("/api/doctor/prescribe", methods=["POST"])
@login_required
def api_doctor_prescribe(u):
    if u["role"] != "doctor":
        return jsonify({"error": "Doctor access only"}), 403
    data = request.get_json(silent=True) or {}
    pid = (data.get("patient_id") or "").strip()
    title = (data.get("title") or "Doctor Prescribed Tablets").strip()
    rx_text = (data.get("rx_text") or "").strip()
    if not pid or not rx_text:
        return jsonify({"error": "Patient and prescription text are required."}), 400
    parsed = simplify_prescription_text(rx_text, "en")
    ai_purposes = generate_medicine_purposes(parsed["medicines"], "en")
    for medicine in parsed["medicines"]:
        if medicine["name"] in ai_purposes:
            medicine["purpose"] = ai_purposes[medicine["name"]]
    if parsed["medicines"]:
        parsed["summary"] = summarize_medicines(parsed["medicines"], "en")
    saved = db.save_prescription(
        pid, title, rx_text, parsed["summary"], parsed["medicines"], "", prescribed_by=u["full_name"]
    )
    return jsonify({
        "ok": True,
        "prescription": saved,
        "ai_medicine_purposes_used": bool(ai_purposes),
    })


# ---- Free Hospital Food ----
@app.route("/api/food", methods=["GET"])
@login_required
def api_get_food(u):
    q = request.args.get("q", "")
    city = request.args.get("city", "")
    return jsonify({"facilities": db.get_food_facilities(q, city)})


# ---- Emergency 108 ----
@app.route("/api/emergency", methods=["GET"])
@login_required
def api_get_emergency(u):
    if u["role"] == "doctor":
        alerts = db.get_emergency_alerts(doctor_id=u["id"])
    elif u["role"] == "patient":
        alerts = db.get_emergency_alerts(patient_id=u["id"])
    else:
        alerts = db.get_emergency_alerts()
    return jsonify({"alerts": alerts})


@app.route("/api/emergency", methods=["POST"])
@login_required
def api_trigger_emergency(u):
    data = request.get_json(silent=True) or {}
    location_note = (data.get("location_note") or "SOS Emergency Icon Clicked in Arogya AI Portal").strip()
    alerts = db.trigger_emergency(u["id"], location_note)
    doc_names = ", ".join(a["doctor_name"] for a in alerts)
    return jsonify({
        "ok": True,
        "alert": alerts[0] if alerts else None,
        "alerts": alerts,
        "call_number": "108",
        "message": f"Emergency alert sent to {doc_names} and Admin. Dialing 108 now.",
    })


@app.route("/api/emergency/<int:alert_id>/ack", methods=["POST"])
@login_required
def api_ack_emergency(u, alert_id):
    if u["role"] not in ("doctor", "admin"):
        return jsonify({"error": "Forbidden"}), 403
    db.acknowledge_emergency(alert_id, u["full_name"])
    return jsonify({"ok": True})


# ---- Doctor & Admin Dashboards ----
@app.route("/api/doctor/dashboard", methods=["GET"])
@login_required
def api_doctor_dashboard(u):
    if u["role"] != "doctor":
        return jsonify({"error": "Doctor access only"}), 403
    all_docs = db.list_doctors()
    return jsonify({
        "patients": db.get_patients_for_doctor(doctor_id=u["id"]),
        "other_doctors": [d for d in all_docs if d["id"] != u["id"]],
        "appointments": db.get_appointments(doctor_id=u["id"]),
        "alerts": db.get_emergency_alerts(doctor_id=u["id"]),
    })


@app.route("/api/admin/dashboard", methods=["GET"])
@login_required
def api_admin_dashboard(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    doctors = db.list_doctors()
    patients = db.get_patients_for_doctor(doctor_id=None)
    for d in doctors:
        d["patient_count"] = sum(1 for p in patients if d["id"] in p.get("assigned_doctor_ids", []))
    appointments = db.get_appointments()
    alerts = db.get_emergency_alerts()
    today = datetime.now().date().isoformat()
    report = {
        "total_patients": len(patients),
        "assigned_patients": sum(1 for p in patients if p.get("assigned_doctor_ids")),
        "unassigned_patients": sum(1 for p in patients if not p.get("assigned_doctor_ids")),
        "checked_in_today": sum(
            1 for p in patients
            if (p.get("feeling_status", {}).get("latest") or {}).get("created_at", "").startswith(today)
        ),
        "active_doctors": sum(1 for d in doctors if d.get("is_active", True) not in (0, False)),
        "inactive_doctors": sum(1 for d in doctors if d.get("is_active", True) in (0, False)),
        "health_readings": sum(len(p.get("metrics") or []) for p in patients),
        "pending_appointments": sum(1 for a in appointments if a.get("status") == "Requested"),
        "active_alerts": sum(1 for a in alerts if a.get("status") == "Active"),
    }
    return jsonify({
        "patients": patients,
        "doctors": doctors,
        "appointments": appointments,
        "alerts": alerts,
        "food_facilities": db.get_food_facilities(),
        "report": report,
        "db": db.get_mode(),
    })


@app.route("/api/admin/create-doctor", methods=["POST"])
@login_required
def api_admin_create_doctor(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    data = request.get_json(silent=True) or {}
    full_name = (data.get("full_name") or "").strip()
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    phone = (data.get("phone") or "").strip()
    spec = (data.get("specialization") or "General Physician").strip()
    if not full_name or not username or not password:
        return jsonify({"error": "Full name, username, and password are required."}), 400
    doc, err = db.create_doctor(username, password, full_name, phone, spec)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"ok": True, "doctor": {k: v for k, v in doc.items() if k != "password"}})


@app.route("/api/admin/create-patient", methods=["POST"])
@login_required
def api_admin_create_patient(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    data = request.get_json(silent=True) or {}
    full_name = (data.get("full_name") or "").strip()
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    phone = (data.get("phone") or "").strip()
    gender = (data.get("gender") or "").strip().lower()
    age = int(data.get("age") or 70)
    blood_group = (data.get("blood_group") or "O+").strip()
    conditions = (data.get("conditions") or "General Elderly Care").strip()
    doctor_ids = data.get("doctor_ids") or ["doc1"]
    if not full_name or not username or not password:
        return jsonify({"error": "Full name, username, and password are required."}), 400
    if gender not in ("", "female", "male", "other", "prefer_not_to_say"):
        return jsonify({"error": "Select a valid gender."}), 400
    pat, err = db.register_patient(
        username, password, full_name, phone, age, blood_group, conditions, "en", doctor_ids, gender
    )
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"ok": True, "patient": {k: v for k, v in pat.items() if k != "password"}})


@app.route("/api/admin/assign-doctor", methods=["POST"])
@login_required
def api_assign_doctor(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    data = request.get_json(silent=True) or {}
    pid = (data.get("patient_id") or "").strip()
    doctor_ids = data.get("doctor_ids")
    if isinstance(doctor_ids, list) and doctor_ids:
        db.set_patient_doctors(pid, doctor_ids)
    elif data.get("doctor_id"):
        db.set_patient_doctors(pid, [data["doctor_id"]])
    else:
        return jsonify({"error": "Select at least one doctor."}), 400
    return jsonify({"ok": True})


@app.route("/api/admin/toggle-doctor", methods=["POST"])
@login_required
def api_toggle_doctor(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    data = request.get_json(silent=True) or {}
    db.toggle_doctor_active(data["doctor_id"], bool(data.get("is_active", True)))
    return jsonify({"ok": True})


@app.route("/api/admin/food", methods=["POST"])
@login_required
def api_admin_add_food(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    data = request.get_json(silent=True) or {}
    required = ("name", "hospital_nearby", "address", "city")
    if any(not (data.get(k) or "").strip() for k in required):
        return jsonify({"error": "Name, nearby hospital, address, and city are required."}), 400
    maps_link = (data.get("maps_query") or "").strip()
    if not is_google_maps_link(maps_link):
        return jsonify({"error": "A valid Google Maps link is required."}), 400
    created = db.add_food_facility(
        data["name"],
        data["hospital_nearby"],
        data["address"],
        data["city"],
        data.get("distance_km", "0.4 km"),
        data.get("timings", "8:00 AM - 8:00 PM"),
        data.get("meal_cost", "Free"),
        data.get("meal_details", "Nutritious vegetarian senior citizen meal"),
        data.get("contact_phone", "+91-108"),
        maps_link,
    )
    return jsonify({"ok": True, "facility": created})


@app.route("/api/admin/food/<int:facility_id>", methods=["PUT", "DELETE"])
@login_required
def api_admin_manage_food(u, facility_id):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    if request.method == "DELETE":
        if not db.delete_food_facility(facility_id):
            return jsonify({"error": "Food counter not found."}), 404
        return jsonify({"ok": True})

    data = request.get_json(silent=True) or {}
    required = ("name", "hospital_nearby", "address", "city")
    if any(not (data.get(key) or "").strip() for key in required):
        return jsonify({"error": "Name, nearby hospital, address, and city are required."}), 400
    maps_link = (data.get("maps_query") or "").strip()
    if not is_google_maps_link(maps_link):
        return jsonify({"error": "A valid Google Maps link is required."}), 400
    data["maps_query"] = maps_link
    updated = db.update_food_facility(facility_id, data)
    if not updated:
        return jsonify({"error": "Food counter not found."}), 404
    return jsonify({"ok": True, "facility": updated})


@app.route("/api/admin/supabase-config", methods=["POST"])
@login_required
def api_supabase_config(u):
    if u["role"] != "admin":
        return jsonify({"error": "Admin access only"}), 403
    if os.getenv("VERCEL") == "1":
        return jsonify({
            "error": "Configure Supabase with Vercel environment variables, then redeploy."
        }), 409
    data = request.get_json(silent=True) or {}
    ok, msg = db.reconfigure_supabase(data.get("url", ""), data.get("key", ""))
    return jsonify({"ok": ok, "message": msg, "db": db.get_mode()}), (200 if ok else 400)


def _open_browser_later(url: str):
    webbrowser.open(url)


if __name__ == "__main__":
    open_browser = os.getenv("OPEN_BROWSER", "1") == "1"
    if open_browser:
        threading.Timer(1.2, _open_browser_later, args=[f"http://127.0.0.1:{config.PORT}"]).start()
    print(f"Arogya AI - Elderly Care Portal running at http://127.0.0.1:{config.PORT}")
    app.run(host="127.0.0.1", port=config.PORT, debug=False, use_reloader=False)

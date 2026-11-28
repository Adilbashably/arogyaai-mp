import os
import tempfile
from pathlib import Path
from unittest.mock import patch

# Use an isolated temporary DB for automated tests so production/demo seed stays clean
os.environ["OPEN_BROWSER"] = "0"
import config
test_db = Path(tempfile.gettempdir()) / "arogya_test_suite.db"
if test_db.exists():
    test_db.unlink()
config.LOCAL_DB_PATH = test_db
config.SUPABASE_URL = "https://configured-project.supabase.co"
config.SUPABASE_KEY = "test-key"
config.DATABASE_BACKEND = "sqlite"

from app import app, db
from ai_ocr import (
    generate_chatbot_reply,
    generate_medicine_purposes,
    generate_report_advice,
    generate_speech_audio,
    simplify_prescription_text,
)
from db import DatabaseManager
db.__init__()
assert db.use_supabase is False
assert db.get_mode()["backend"] == "Local SQLite"


def run_tests():
    registration_client = app.test_client()
    registration = registration_client.post(
        "/api/register",
        json={
            "username": "gender_patient",
            "password": "test-password",
            "full_name": "Gender Test Patient",
            "gender": "female",
        },
    )
    assert registration.status_code == 200, registration.get_json()
    assert registration.get_json()["user"]["gender"] == "female"

    # 1. Patient login & 6-hour feeling lock test
    c_pat = app.test_client()
    r = c_pat.post("/api/login", json={"username": "patient1", "password": "1234"})
    assert r.status_code == 200, r.get_json()
    for language in ("en", "hi", "kn"):
        preference_response = c_pat.post("/api/preferences", json={"language": language})
        assert preference_response.status_code == 200
        assert preference_response.get_json()["user"]["language"] == language
    c_pat.post("/api/preferences", json={"language": "en"})

    for language, text in (("en", "Hello"), ("hi", "नमस्ते"), ("kn", "ನಮಸ್ಕಾರ")):
        with patch("app.generate_speech_audio", return_value={"data": "dGVzdA==", "mime_type": "audio/wav"}) as speech_mock:
            speech_response = c_pat.post("/api/speech", json={"text": text, "language": language})
        assert speech_response.status_code == 200
        assert speech_response.get_json()["mime_type"] == "audio/wav"
        assert speech_response.get_json()["audio"] == "dGVzdA=="
        speech_mock.assert_called_once_with(text, language)
    assert c_pat.post("/api/speech", json={"text": "Hello", "language": "bn"}).status_code == 400
    assert app.test_client().post(
        "/api/speech", json={"text": "ನಮಸ್ಕಾರ", "language": "kn"}
    ).status_code == 401
    pat_data = r.get_json()["user"]
    assert pat_data["feeling_status"]["is_locked"] is False, "patient1 should start unlocked so login popup triggers"

    r = c_pat.post("/api/feeling", json={"feeling_code": "good", "feeling_label": "Feeling Good", "note": "Slept well"})
    assert r.status_code == 200, r.get_json()
    fs = r.get_json()["status"]
    assert fs["is_locked"] is True
    assert fs["remaining_seconds"] > 5 * 3600

    # Second attempt within 6 hours MUST be locked (423)
    r_locked = c_pat.post("/api/feeling", json={"feeling_code": "unwell", "feeling_label": "Not Feeling Well"})
    assert r_locked.status_code == 423, f"Expected 423 Locked, got {r_locked.status_code}"

    # 2. Health, Chatbot (EN/HI/KN), Doctor Chat, OCR, Food
    home_html = app.test_client().get("/").get_data(as_text=True)
    static_css = app.test_client().get("/static/css/styles.css")
    assert static_css.status_code == 200
    assert b".app-shell" in static_css.data
    assert "When is my next appointment?" in home_html
    assert "List my current medicines" in home_html
    assert "Who are my assigned doctors" in home_html
    assert '<option value="en">English</option>' in home_html
    assert '<option value="kn">ಕನ್ನಡ (Kannada)</option>' in home_html
    assert '<option value="hi">हिन्दी (Hindi)</option>' in home_html
    assert "translate.google.com" not in home_html
    assert "google.translate" not in home_html
    assert '<option value="bn">' not in home_html
    assert 'id="regGender"' in home_html
    assert 'id="newPatGender"' in home_html

    assert c_pat.get("/api/health").status_code == 200
    r_bp = c_pat.post("/api/health", json={"bp_systolic": 124, "bp_diastolic": 78, "blood_sugar": 118, "heart_rate": 72, "notes": "Test"})
    assert r_bp.status_code == 403, "Patients must not be able to update their vitals"

    for lang in ("en", "hi", "kn"):
        r_bot = c_pat.post("/api/chatbot", json={"message_text": "Tell me about my blood pressure", "language": lang})
        assert r_bot.status_code == 200
        assert len(r_bot.get_json()["bot_message"]["message_text"]) > 10

    r_chat = c_pat.post("/api/doctor-chat", json={"message_text": "Doctor, I feel good today", "via_voice": True})
    assert r_chat.status_code == 200
    assert r_chat.get_json()["message"]["via_voice"] is True

    with patch(
        "app.generate_medicine_purposes",
        return_value={
            "Amlodipine (5mg)": "Commonly used to treat high blood pressure.",
            "Metformin (500mg)": "Commonly used to manage type 2 diabetes.",
        },
    ), patch("app.generate_report_advice", return_value=None):
        r_ocr = c_pat.post(
            "/api/prescriptions/analyze",
            data={"title": "Test Rx", "ocr_text": "Tab Amlodipine 5mg - 1-0-0 (After Breakfast)\nTab Metformin 500mg - 1-0-1 (After Food)", "language": "en"},
        )
    assert r_ocr.status_code == 200
    ocr_prescription = r_ocr.get_json()["prescription"]
    assert len(ocr_prescription["medicines"]) == 2
    assert r_ocr.get_json()["ai_medicine_purposes_used"] is True
    assert "Amlodipine (5mg)" in ocr_prescription["simplified_summary"]
    assert "1 tablet once every morning" in ocr_prescription["simplified_summary"]
    assert "Commonly used to treat high blood pressure." in ocr_prescription["simplified_summary"]
    assert "Metformin (500mg)" in ocr_prescription["simplified_summary"]
    with patch("app.generate_report_advice", return_value="AI explanation: the report contains the entered readings."):
        r_ai_report = c_pat.post(
            "/api/prescriptions/analyze",
            data={"title": "AI report", "ocr_text": "BP 124/78 mmHg", "language": "en"},
        )
    assert r_ai_report.status_code == 200
    assert r_ai_report.get_json()["ai_advice_used"] is True
    assert "AI explanation" in r_ai_report.get_json()["prescription"]["simplified_summary"]
    r_unicode = c_pat.post(
        "/api/chatbot",
        json={"message_text": "ನನ್ನ ಔಷಧಿಗಳು ಯಾವುವು?", "language": "kn"},
    )
    assert r_unicode.status_code == 200
    assert r_unicode.get_json()["user_message"]["message_text"] == "ನನ್ನ ಔಷಧಿಗಳು ಯಾವುವು?"

    unknown_med = simplify_prescription_text("Tab UnknownDrug 20mg - 1-0-0", "en")
    assert "Purpose not identified from the medicine name." in unknown_med["medicines"][0]["purpose"]
    assert "Prescribed medication — confirm exact purpose with your doctor." not in unknown_med["summary"]
    kannada_med = simplify_prescription_text("Tab Amlodipine 5mg - 1-0-0 (After Breakfast)", "kn")
    assert "ರಕ್ತದೊತ್ತಡ" in kannada_med["medicines"][0]["purpose"]
    assert "ಬೆಳಿಗ್ಗೆ" in kannada_med["summary"]

    medicine_response = type("Response", (), {
        "ok": True,
        "json": lambda self: {"candidates": [{"content": {"parts": [{
            "text": '{"Metformin (500mg)":"Commonly used to manage type 2 diabetes."}'
        }]}}]},
    })()
    with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
        "ai_ocr.requests.post", return_value=medicine_response
    ) as medicine_post:
        purposes = generate_medicine_purposes(
            [{"name": "Metformin (500mg)", "timing": "after food"}], "en"
        )
    assert purposes["Metformin (500mg)"] == "Commonly used to manage type 2 diabetes."
    medicine_prompt = medicine_post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
    assert "Metformin (500mg)" in medicine_prompt
    assert "patient" not in medicine_prompt.lower()
    assert "older adult can understand" in medicine_prompt
    assert "Avoid medical jargon" in medicine_prompt
    assert "no Markdown, asterisks" in medicine_prompt

    report_response = type("Response", (), {
        "ok": True,
        "json": lambda self: {"candidates": [{"content": {"parts": [{"text": "ಔಷಧಿಯ ಸರಳ ವಿವರಣೆ."}]}}]},
    })()
    with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
        "ai_ocr.requests.post", return_value=report_response
    ) as report_post:
        report_advice = generate_report_advice("Amlodipine 5mg", "kn")
    assert report_advice == "ಔಷಧಿಯ ಸರಳ ವಿವರಣೆ."
    report_prompt = report_post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
    assert "simple Kannada" in report_prompt
    assert "Avoid medical jargon" in report_prompt
    assert "no Markdown, asterisks" in report_prompt

    speech_response_data = {
        "steps": [{
            "type": "model_output",
            "content": [{"type": "audio", "data": "dGVzdA==", "mime_type": "audio/wav"}],
        }]
    }
    tts_response = type("Response", (), {
        "ok": True,
        "json": lambda self: speech_response_data,
    })()
    for lang, language in (("en", "English"), ("hi", "Hindi"), ("kn", "Kannada")):
        with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
            "ai_ocr.requests.post", return_value=tts_response
        ) as tts_post:
            audio = generate_speech_audio("Speech test", lang)
        assert audio == {"data": "dGVzdA==", "mime_type": "audio/wav"}
        assert tts_post.call_args.args[0].endswith("/v1beta/interactions")
        assert tts_post.call_args.kwargs["json"]["model"] == config.GEMINI_TTS_MODEL
        assert f"Speak clearly and slowly in {language}" in tts_post.call_args.kwargs["json"]["input"][0]["content"][0]["annotations"][0]["style"]

    # Unmatched natural-language questions go to Gemini with the requested language.
    gemini_response = type("Response", (), {
        "ok": True,
        "json": lambda self: {"candidates": [{"content": {"parts": [{"text": "Respuesta de prueba"}]}}]},
    })()
    with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
        "ai_ocr.requests.post", return_value=gemini_response
    ) as gemini_post:
        reply, available = generate_chatbot_reply(
            "What is my blood pressure today?",
            "en",
            "Asha",
            {"role": "patient", "latest_metric": {"bp_systolic": 130, "bp_diastolic": 85}},
            [],
        )
    assert (reply, available) == ("Respuesta de prueba", True)
    prompt = gemini_post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
    assert "simple English" in prompt
    assert "What is my blood pressure today?" in prompt
    assert "130/85" in prompt
    assert "Do not refuse or redirect a question only because it is outside healthcare" in prompt
    assert "give direct, useful educational information" in prompt
    assert "do not give a blanket refusal" in prompt
    assert "suitable for an older adult" in prompt
    assert "explain any necessary technical or medical term immediately in plain words" in prompt
    assert "plain text without Markdown, asterisks" in prompt
    assert gemini_post.call_args.kwargs["headers"]["x-goog-api-key"] == "test-key"
    assert "key=" not in gemini_post.call_args.args[0]

    amlodipine_response = type("Response", (), {
        "ok": True,
        "json": lambda self: {"candidates": [{"content": {"parts": [{
            "text": "Amlodipine is commonly used to treat high blood pressure and sometimes angina. It relaxes blood vessels. The reason it was prescribed for you depends on your clinician's assessment."
        }]}}]},
    })()
    with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
        "ai_ocr.requests.post", return_value=amlodipine_response
    ) as amlodipine_post:
        amlodipine_reply, available = generate_chatbot_reply(
            "What is amlodipine commonly used for?",
            "en",
            "Asha",
            {"role": "patient"},
            [],
        )
    assert available is True
    assert "commonly used to treat high blood pressure" in amlodipine_reply
    assert "commonly used for" in amlodipine_post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"].lower()

    localized_answers = [
        {"candidates": [{"content": {"parts": [{"text": "आपका रक्तचाप डॉक्टर द्वारा दर्ज रीडिंग में दिखेगा।"}]}}]},
        {"candidates": [{"content": {"parts": [{"text": "ನಿಮ್ಮ ರಕ್ತದೊತ್ತಡವನ್ನು ವೈದ್ಯರು ದಾಖಲಿಸಿದ ಅಳತೆಗಳಲ್ಲಿ ನೋಡಬಹುದು."}]}}]},
    ]
    with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
        "ai_ocr.requests.post",
        side_effect=[
            type("Response", (), {"ok": True, "json": lambda self, data=data: data})()
            for data in localized_answers
        ],
    ) as localized_post:
        for language, question, expected_language, expected_answer in (
            ("hi", "मेरा रक्तचाप क्या है?", "simple Hindi", "आपका रक्तचाप"),
            ("kn", "ನನ್ನ ರಕ್ತದೊತ್ತಡ ಎಷ್ಟು?", "simple Kannada", "ನಿಮ್ಮ ರಕ್ತದೊತ್ತಡ"),
        ):
            localized_reply, localized_available = generate_chatbot_reply(
                question, language, "Asha", {"role": "patient"}, []
            )
            assert localized_available is True
            assert expected_answer in localized_reply
            localized_prompt = localized_post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
            assert expected_language in localized_prompt
            assert question in localized_prompt

    rejected_response = type("Response", (), {"ok": False, "status_code": 403})()
    with patch("ai_ocr.config.GEMINI_API_KEY", "test-key"), patch(
        "ai_ocr.requests.post", return_value=rejected_response
    ):
        failure_reply, available = generate_chatbot_reply(
            "How can I organize my daily schedule?", "en", "Asha", {"role": "admin"}, []
        )
    assert available is False
    assert "HTTP 403" in failure_reply
    assert "test-key" not in failure_reply

    with patch("ai_ocr.config.GEMINI_API_KEY", ""), patch("ai_ocr.requests.post") as no_key_post:
        missing_key_reply, available = generate_chatbot_reply(
            "What is my blood pressure today?", "en", "Asha", {"role": "patient"}, []
        )
    assert available is False
    assert "not configured" in missing_key_reply
    no_key_post.assert_not_called()

    # Staff accounts can use the assistant with role-specific context and history.
    for username, role in (("doc1", "doctor"), ("admin", "admin")):
        staff_client = app.test_client()
        login = staff_client.post("/api/login", json={"username": username, "password": "1234" if role == "doctor" else "admin123"})
        assert login.status_code == 200, login.get_json()
        captured = {}

        def fake_chatbot_reply(message, language, name, context, history):
            captured.update(context=context, history=history)
            return "AI test answer", True

        with patch("app.generate_chatbot_reply", side_effect=fake_chatbot_reply):
            response = staff_client.post(
                "/api/chatbot",
                json={"message_text": "Give me an overview", "language": "en"},
            )
        assert response.status_code == 200, response.get_json()
        assert response.get_json()["ai_available"] is True
        assert captured["context"]["role"] == role
        assert captured["history"] == []
        messages = staff_client.get("/api/chatbot").get_json()["messages"]
        assert [message["sender"] for message in messages] == [role, "bot"]

    r_food = c_pat.get("/api/food?city=Kolkata")
    assert r_food.status_code == 200
    assert len(r_food.get_json()["facilities"]) >= 2

    # 3. Emergency 108 SOS
    r_sos = c_pat.post("/api/emergency", json={"location_note": "Test SOS"})
    assert r_sos.status_code == 200
    sos_json = r_sos.get_json()
    assert sos_json["call_number"] == "108"
    alert_id = sos_json["alert"]["id"]

    # 4. Doctor sees patient's locked feeling status + emergency alert
    c_doc = app.test_client()
    assert c_doc.post("/api/login", json={"username": "doc1", "password": "1234"}).status_code == 200
    assert c_doc.post(
        "/api/health",
        json={"patient_id": "pat1", "bp_systolic": 124, "bp_diastolic": 78, "blood_sugar": 118, "heart_rate": 72},
    ).status_code == 200
    c_doc2 = app.test_client()
    assert c_doc2.post("/api/login", json={"username": "doc2", "password": "1234"}).status_code == 200
    assert c_doc2.post(
        "/api/health",
        json={"patient_id": "pat2", "bp_systolic": 124, "bp_diastolic": 78},
    ).status_code == 403
    unassigned_rx = db.save_prescription(
        "pat2", "Other doctor record", "Tab Metformin 500mg", "Medication details",
        [{"name": "Metformin (500mg)", "purpose": "Diabetes", "timing": "After food", "warning": ""}],
    )
    assert c_doc2.delete(
        f"/api/prescriptions/{unassigned_rx['id']}?patient_id=pat2"
    ).status_code == 403
    assert c_pat.delete(
        f"/api/prescriptions/{ocr_prescription['id']}?patient_id=pat1"
    ).status_code == 403
    delete_rx = c_doc.delete(
        f"/api/prescriptions/{ocr_prescription['id']}?patient_id=pat1"
    )
    assert delete_rx.status_code == 200, delete_rx.get_json()
    assert c_doc.delete(
        f"/api/prescriptions/{ocr_prescription['id']}?patient_id=pat1"
    ).status_code == 404
    doc_dash = c_doc.get("/api/doctor/dashboard").get_json()
    pat1_doc = [p for p in doc_dash["patients"] if p["id"] == "pat1"][0]
    assert pat1_doc["feeling_status"]["is_locked"] is True
    assert pat1_doc["feeling_status"]["latest"]["feeling_label"] == "Feeling Good"
    assert any(a["id"] == alert_id and a["status"] == "Active" for a in doc_dash["alerts"])

    # Doctor replies with voice
    assert c_doc.post("/api/doctor-chat", json={"patient_id": "pat1", "message_text": "Keep taking your medicine on time.", "via_voice": True}).status_code == 200

    # 5. Admin sees patient's locked feeling status + emergency alert, and acknowledges alert
    c_adm = app.test_client()
    assert c_adm.post("/api/login", json={"username": "admin", "password": "admin123"}).status_code == 200
    created_patient_response = c_adm.post(
        "/api/admin/create-patient",
        json={
            "username": "admin_gender_patient",
            "password": "test-password",
            "full_name": "Admin Created Patient",
            "gender": "other",
            "doctor_ids": ["doc1"],
        },
    )
    assert created_patient_response.status_code == 200, created_patient_response.get_json()
    assert created_patient_response.get_json()["patient"]["gender"] == "other"
    assert c_adm.post(
        "/api/health",
        json={"patient_id": "pat1", "bp_systolic": 120, "bp_diastolic": 80},
    ).status_code == 403
    adm_dash = c_adm.get("/api/admin/dashboard").get_json()
    assert adm_dash["report"]["total_patients"] >= 2
    assert adm_dash["report"]["active_doctors"] >= 1
    pat1_adm = [p for p in adm_dash["patients"] if p["id"] == "pat1"][0]
    assert pat1_adm["feeling_status"]["is_locked"] is True
    assert any(a["id"] == alert_id for a in adm_dash["alerts"])
    assert c_adm.post(f"/api/emergency/{alert_id}/ack").status_code == 200

    food = adm_dash["food_facilities"][0]
    assert c_pat.put(f"/api/admin/food/{food['id']}", json=dict(food, name="Unauthorized")).status_code == 403
    maps_link = "https://maps.app.goo.gl/example"
    updated = dict(food, name="Test Updated Counter", maps_query=maps_link)
    update_response = c_adm.put(f"/api/admin/food/{food['id']}", json=updated)
    assert update_response.status_code == 200
    assert update_response.get_json()["facility"]["maps_query"] == maps_link
    assert c_adm.put(
        f"/api/admin/food/{food['id']}", json=dict(updated, maps_query="https://example.com/")
    ).status_code == 400
    assert any(
        item["name"] == "Test Updated Counter" and item["maps_query"] == maps_link
        for item in c_adm.get("/api/admin/dashboard").get_json()["food_facilities"]
    )
    new_food = {
        "name": "Test Food Counter",
        "hospital_nearby": "Test Hospital",
        "address": "1 Test Road",
        "city": "Test City",
        "maps_query": maps_link,
    }
    assert c_adm.post(
        "/api/admin/food", json=dict(new_food, maps_query="https://example.com/")
    ).status_code == 400
    created_food_response = c_adm.post("/api/admin/food", json=new_food)
    assert created_food_response.status_code == 200
    created_food = created_food_response.get_json()["facility"]
    assert created_food["maps_query"] == maps_link
    assert c_adm.delete(f"/api/admin/food/{created_food['id']}").status_code == 200
    assert c_adm.delete(f"/api/admin/food/{food['id']}").status_code == 200
    assert c_adm.delete(f"/api/admin/food/{food['id']}").status_code == 404

    wrong_role = app.test_client()
    assert wrong_role.post(
        "/api/login",
        json={"username": "patient1", "password": "1234", "expected_role": "doctor"},
    ).status_code == 403
    assert app.test_client().get("/login").status_code == 200
    for role in ("patient", "doctor", "admin"):
        assert app.test_client().get(f"/login/{role}").status_code == 200

    with tempfile.TemporaryDirectory() as runtime_dir:
        runtime_path = Path(runtime_dir)
        env_path = runtime_path / ".env"
        env_path.write_text(
            "GEMINI_API_KEY=keep-this-setting\nPORT=5000\nSUPABASE_URL=https://old.example\nSUPABASE_KEY=old-key\n",
            encoding="utf-8",
        )
        manager = object.__new__(DatabaseManager)
        manager.use_supabase = False
        manager.last_error = ""
        with patch("db.config.RUNTIME_DIR", runtime_path), patch(
            "db.SupabaseREST.test_connection", return_value=(True, "Connected to Supabase")
        ):
            connected, _ = manager.reconfigure_supabase("https://new.example", "new-key")
            saved_env = env_path.read_text(encoding="utf-8")
            assert "GEMINI_API_KEY=keep-this-setting" in saved_env
            assert "PORT=5000" in saved_env
            assert "SUPABASE_URL=https://new.example" in saved_env
            assert "SUPABASE_KEY=new-key" in saved_env
            assert "DATABASE_BACKEND=auto" in saved_env
            manager.reconfigure_supabase("", "")
        assert connected is True
        saved_env = env_path.read_text(encoding="utf-8")
        assert "DATABASE_BACKEND=sqlite" in saved_env

    print("ALL INTEGRATION ASSERTIONS PASSED!")


if __name__ == "__main__":
    run_tests()

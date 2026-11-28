import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import requests

import config


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    s = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class SupabaseREST:
    """Lightweight Supabase PostgREST client using requests (PyInstaller-friendly)."""

    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.key = key
        self.headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def enabled(self) -> bool:
        return bool(self.url and self.key)

    def select(self, table: str, params: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        r = requests.get(
            f"{self.url}/rest/v1/{table}",
            headers=self.headers,
            params=params or {},
            timeout=8,
        )
        r.raise_for_status()
        return r.json()

    def insert(self, table: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        r = requests.post(
            f"{self.url}/rest/v1/{table}",
            headers=self.headers,
            json=payload,
            timeout=8,
        )
        r.raise_for_status()
        data = r.json()
        return data[0] if isinstance(data, list) and data else data

    def update(self, table: str, filters: Dict[str, str], payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        r = requests.patch(
            f"{self.url}/rest/v1/{table}",
            headers=self.headers,
            params=filters,
            json=payload,
            timeout=8,
        )
        r.raise_for_status()
        return r.json()

    def delete(self, table: str, filters: Dict[str, str]) -> None:
        r = requests.delete(
            f"{self.url}/rest/v1/{table}",
            headers=self.headers,
            params=filters,
            timeout=8,
        )
        r.raise_for_status()

    def test_connection(self) -> Tuple[bool, str]:
        try:
            self.select("app_users", {"select": "id", "limit": "1"})
            return True, "Connected to Supabase"
        except Exception as exc:
            return False, str(exc)


class DatabaseManager:
    """Unified database manager: uses Supabase REST when configured, with automatic SQLite fallback."""

    def __init__(self):
        self.sb = SupabaseREST(config.SUPABASE_URL, config.SUPABASE_KEY)
        self.use_supabase = False
        self.last_error = ""
        self._init_sqlite()
        if config.DATABASE_BACKEND != "sqlite" and self.sb.enabled():
            ok, msg = self.sb.test_connection()
            if ok:
                self.use_supabase = True
            else:
                self.last_error = f"Supabase unreachable ({msg}); using local SQLite."

    def _save_runtime_settings(self, values: Dict[str, str]) -> None:
        env_path = config.RUNTIME_DIR / ".env"
        existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
        lines = []
        written = set()
        for line in existing_lines:
            name = line.partition("=")[0].strip()
            if name in values:
                if name not in written:
                    lines.append(f"{name}={values[name]}")
                    written.add(name)
            else:
                lines.append(line)
        lines.extend(f"{name}={value}" for name, value in values.items() if name not in written)
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def reconfigure_supabase(self, url: str, key: str) -> Tuple[bool, str]:
        url = url.strip().rstrip("/")
        key = key.strip()
        if not url or not key:
            self._save_runtime_settings({"DATABASE_BACKEND": "sqlite"})
            self.use_supabase = False
            self.sb = SupabaseREST("", "")
            self.last_error = ""
            return True, "Switched to Local SQLite mode."
        candidate = SupabaseREST(url, key)
        ok, msg = candidate.test_connection()
        if ok:
            self._save_runtime_settings({
                "SUPABASE_URL": url,
                "SUPABASE_KEY": key,
                "DATABASE_BACKEND": "auto",
            })
            self.sb = candidate
            self.use_supabase = True
            self.last_error = ""
            return True, "Connected to Supabase and saved to .env!"
        return False, f"Supabase connection failed: {msg}"

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(config.LOCAL_DB_PATH))
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_column(self, conn: sqlite3.Connection, table: str, col: str, col_def: str) -> None:
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

    def _init_sqlite(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password TEXT NOT NULL,
                    role TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    phone TEXT DEFAULT '',
                    language TEXT DEFAULT 'en',
                    font_scale TEXT DEFAULT 'large',
                    assigned_doctor_id TEXT DEFAULT '',
                    age INTEGER DEFAULT 70,
                    gender TEXT DEFAULT '',
                    blood_group TEXT DEFAULT 'O+',
                    medical_conditions TEXT DEFAULT '',
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS patient_doctors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    doctor_id TEXT NOT NULL,
                    is_primary INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    UNIQUE(patient_id, doctor_id)
                );
                CREATE TABLE IF NOT EXISTS feeling_checkins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    feeling_code TEXT NOT NULL,
                    feeling_label TEXT NOT NULL,
                    note TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    locked_until TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS health_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    bp_systolic INTEGER NOT NULL,
                    bp_diastolic INTEGER NOT NULL,
                    blood_sugar INTEGER,
                    heart_rate INTEGER,
                    notes TEXT DEFAULT '',
                    recorded_by TEXT DEFAULT '',
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    doctor_id TEXT NOT NULL,
                    scheduled_for TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Requested',
                    created_by_role TEXT DEFAULT 'patient',
                    doctor_note TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS doctor_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    doctor_id TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    sender_role TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    message_text TEXT NOT NULL,
                    via_voice INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS doctor_peer_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sender_doctor_id TEXT NOT NULL,
                    receiver_doctor_id TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    patient_ref TEXT DEFAULT '',
                    message_text TEXT NOT NULL,
                    via_voice INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chatbot_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    sender TEXT NOT NULL CHECK (sender IN ('patient', 'doctor', 'admin', 'bot')),
                    message_text TEXT NOT NULL,
                    language TEXT DEFAULT 'en',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS prescriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    raw_ocr_text TEXT NOT NULL,
                    simplified_summary TEXT NOT NULL,
                    medicines_json TEXT NOT NULL,
                    image_name TEXT DEFAULT '',
                    prescribed_by TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS food_facilities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    hospital_nearby TEXT NOT NULL,
                    address TEXT NOT NULL,
                    city TEXT NOT NULL,
                    distance_km TEXT NOT NULL,
                    timings TEXT NOT NULL,
                    meal_cost TEXT NOT NULL,
                    meal_details TEXT NOT NULL,
                    contact_phone TEXT NOT NULL,
                    maps_query TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS emergency_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    patient_id TEXT NOT NULL,
                    patient_name TEXT NOT NULL,
                    doctor_id TEXT NOT NULL,
                    doctor_name TEXT NOT NULL,
                    emergency_number TEXT NOT NULL DEFAULT '108',
                    location_note TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'Active',
                    acknowledged_by TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            # Migrate existing DBs safely if columns were added
            self._ensure_column(conn, "app_users", "is_active", "INTEGER DEFAULT 1")
            self._ensure_column(conn, "app_users", "gender", "TEXT DEFAULT ''")
            self._ensure_column(conn, "health_metrics", "recorded_by", "TEXT DEFAULT ''")
            self._ensure_column(conn, "appointments", "created_by_role", "TEXT DEFAULT 'patient'")
            self._ensure_column(conn, "appointments", "doctor_note", "TEXT DEFAULT ''")
            self._ensure_column(conn, "prescriptions", "prescribed_by", "TEXT DEFAULT ''")
            self._ensure_column(conn, "food_facilities", "maps_query", "TEXT DEFAULT ''")

            count = conn.execute("SELECT COUNT(*) FROM app_users").fetchone()[0]
            if count == 0:
                self._seed_sqlite(conn)
            else:
                # Ensure patient_doctors is populated for legacy rows
                pd_count = conn.execute("SELECT COUNT(*) FROM patient_doctors").fetchone()[0]
                if pd_count == 0:
                    pats = conn.execute("SELECT id, assigned_doctor_id FROM app_users WHERE role = 'patient'").fetchall()
                    now_iso = iso_now()
                    for p in pats:
                        did = p["assigned_doctor_id"] or "doc1"
                        conn.execute(
                            "INSERT OR IGNORE INTO patient_doctors (patient_id, doctor_id, is_primary, created_at) VALUES (?, ?, 1, ?)",
                            (p["id"], did, now_iso),
                        )

    def _seed_sqlite(self, conn: sqlite3.Connection) -> None:
        now = utc_now()
        now_iso = now.isoformat()
        users = [
            ("doc1", "doc1", "1234", "doctor", "Dr. Ananya Sen", "+91-98300-11223", "en", "normal", "", 42, "A+", "Senior Geriatric Physician (MBBS, MD)", 1, now_iso),
            ("doc2", "doc2", "1234", "doctor", "Dr. Rajesh Verma", "+91-98111-44556", "en", "normal", "", 48, "B+", "Cardiology & General Medicine", 1, now_iso),
            ("admin1", "admin", "admin123", "admin", "Arogya Care Admin", "+91-90000-00108", "en", "normal", "", 38, "O+", "Portal Administrator", 1, now_iso),
            ("pat1", "patient1", "1234", "patient", "Ramesh Sharma", "+91-98765-43210", "en", "large", "doc1", 72, "O+", "Hypertension, Type 2 Diabetes", 1, now_iso),
            ("pat2", "patient2", "1234", "patient", "Meera Devi", "+91-98765-12345", "hi", "large", "doc1", 68, "B+", "Arthritis, Mild Cholesterol", 1, now_iso),
            ("pat3", "patient3", "1234", "patient", "Subhash Chatterjee", "+91-98301-99887", "kn", "large", "doc2", 75, "A+", "Cardiac Care, Blood Pressure", 1, now_iso),
        ]
        conn.executemany(
            """INSERT INTO app_users (id, username, password, role, full_name, phone, language, font_scale,
               assigned_doctor_id, age, blood_group, medical_conditions, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            users,
        )

        # Multi-doctor assignments: pat1 has BOTH doc1 (primary) and doc2 (cardiology consultant)
        conn.executemany(
            "INSERT INTO patient_doctors (patient_id, doctor_id, is_primary, created_at) VALUES (?, ?, ?, ?)",
            [
                ("pat1", "doc1", 1, now_iso),
                ("pat1", "doc2", 0, now_iso),
                ("pat2", "doc1", 1, now_iso),
                ("pat3", "doc2", 1, now_iso),
            ],
        )

        ten_hrs_ago = (now - timedelta(hours=8)).isoformat()
        ten_hrs_lock = (now - timedelta(hours=2)).isoformat()
        one_hr_ago = (now - timedelta(hours=1)).isoformat()
        five_hrs_lock = (now + timedelta(hours=5)).isoformat()
        conn.executemany(
            "INSERT INTO feeling_checkins (patient_id, feeling_code, feeling_label, note, created_at, locked_until) VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("pat1", "good", "Feeling Good", "Morning walk went well.", ten_hrs_ago, ten_hrs_lock),
                ("pat2", "okay", "Feeling Okay", "Slight knee stiffness in the morning.", one_hr_ago, five_hrs_lock),
                ("pat3", "good", "Feeling Good", "Took BP medicine after breakfast.", one_hr_ago, five_hrs_lock),
            ],
        )

        conn.executemany(
            "INSERT INTO health_metrics (patient_id, bp_systolic, bp_diastolic, blood_sugar, heart_rate, notes, recorded_by, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("pat1", 128, 82, 134, 74, "Morning fasting check", "Ramesh Sharma", (now - timedelta(days=2)).isoformat()),
                ("pat1", 132, 84, 142, 76, "Evening reading after walk", "Ramesh Sharma", (now - timedelta(days=1)).isoformat()),
                ("pat1", 126, 80, 128, 72, "Today after breakfast", "Dr. Ananya Sen", (now - timedelta(hours=3)).isoformat()),
                ("pat2", 122, 78, 108, 75, "Regular morning check", "Meera Devi", (now - timedelta(hours=4)).isoformat()),
                ("pat3", 136, 86, 118, 70, "Resting blood pressure", "Dr. Rajesh Verma", (now - timedelta(hours=5)).isoformat()),
            ],
        )

        conn.executemany(
            "INSERT INTO appointments (patient_id, doctor_id, scheduled_for, reason, status, created_by_role, doctor_note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("pat1", "doc1", "Tomorrow, 10:30 AM", "Monthly BP & Diabetes Review", "Confirmed", "doctor", "Bring morning fasting sugar strip", now_iso),
                ("pat1", "doc2", "Next Friday, 11:00 AM", "Cardiac ECG & Follow-up", "Requested", "patient", "", now_iso),
                ("pat2", "doc1", "Thursday, 04:00 PM", "Knee Joint Pain Checkup", "Requested", "patient", "", now_iso),
                ("pat3", "doc2", "Saturday, 09:30 AM", "Routine Cardiac Consultation", "Confirmed", "doctor", "Continue Amlodipine", now_iso),
            ],
        )

        conn.executemany(
            "INSERT INTO doctor_messages (patient_id, doctor_id, sender_id, sender_role, sender_name, message_text, via_voice, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("pat1", "doc1", "doc1", "doctor", "Dr. Ananya Sen", "Namaste Ramesh ji! Your morning BP 126/80 looks very good. Please continue Amlodipine 5mg after breakfast and drink plenty of water.", 0, (now - timedelta(hours=2)).isoformat()),
                ("pat1", "doc1", "pat1", "patient", "Ramesh Sharma", "Thank you Doctor. Should I take Metformin before or after lunch?", 1, (now - timedelta(hours=1, minutes=30)).isoformat()),
                ("pat1", "doc1", "doc1", "doctor", "Dr. Ananya Sen", "Take Metformin 500mg right after lunch and dinner so it is gentle on your stomach.", 0, (now - timedelta(hours=1)).isoformat()),
            ],
        )

        conn.executemany(
            "INSERT INTO doctor_peer_messages (sender_doctor_id, receiver_doctor_id, sender_name, patient_ref, message_text, via_voice, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("doc1", "doc2", "Dr. Ananya Sen", "Ramesh Sharma (pat1)", "Hi Dr. Rajesh, Ramesh ji's BP is steady at 126/80. Please review his ECG during Friday's consult.", 0, (now - timedelta(hours=3)).isoformat()),
                ("doc2", "doc1", "Dr. Rajesh Verma", "Ramesh Sharma (pat1)", "Noted Dr. Ananya. I will check his lipid profile and Atorvastatin dosage on Friday.", 0, (now - timedelta(hours=2)).isoformat()),
            ],
        )

        conn.executemany(
            "INSERT INTO prescriptions (patient_id, title, raw_ocr_text, simplified_summary, medicines_json, image_name, prescribed_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "pat1",
                    "Morning Diabetes & BP Prescription",
                    "Tab Amlodipine 5mg - 1-0-0 (After Breakfast)\nTab Metformin 500mg - 1-0-1 (After Food)\nTab Atorvastatin 10mg - 0-0-1 (At Bedtime)",
                    "You have 3 daily medicines: Amlodipine 5mg once in the morning for blood pressure, Metformin 500mg twice daily after meals for blood sugar, and Atorvastatin 10mg at night for cholesterol.",
                    json.dumps([
                        {"name": "Amlodipine 5mg", "purpose": "Controls high blood pressure", "timing": "1 tablet every morning after breakfast", "warning": "Stand up slowly to avoid mild dizziness."},
                        {"name": "Metformin 500mg", "purpose": "Controls blood sugar (Diabetes)", "timing": "1 tablet after breakfast and 1 after dinner", "warning": "Always take after food; never skip meals."},
                        {"name": "Atorvastatin 10mg", "purpose": "Keeps cholesterol healthy", "timing": "1 tablet at bedtime", "warning": "Avoid grapefruit juice."},
                    ]),
                    "sample_prescription.png",
                    "Dr. Ananya Sen",
                    (now - timedelta(days=1)).isoformat(),
                )
            ],
        )

        conn.executemany(
            "INSERT INTO food_facilities (name, hospital_nearby, address, city, distance_km, timings, meal_cost, meal_details, contact_phone, maps_query) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("Maa Annapurna Rasoi", "AIIMS / Safdarjung Hospital", "Gate 3, Ansari Nagar East, New Delhi", "New Delhi", "0.3 km", "7:30 AM - 2:30 PM & 6:30 PM - 9:00 PM", "Free (Senior Citizens)", "Hot dal, roti, rice, seasonal sabzi & diabetic-friendly khichdi", "+91-11-2658-8500", "AIIMS Gate 3 Ansari Nagar East New Delhi"),
                ("Seva Sadan Hospital Canteen", "SSKM / IPGMER Hospital", "244 AJC Bose Road, Bhowanipore, Kolkata", "Kolkata", "0.2 km", "8:00 AM - 8:30 PM", "Free / ₹10 Token", "Simple steamed rice, moong dal, boiled vegetables & tea", "+91-33-2204-1100", "SSKM Hospital 244 AJC Bose Road Kolkata"),
                ("Gurudwara Langar Seva Kendra", "KEM & Tata Memorial Hospital", "Parel East, Near Hospital Gate 2, Mumbai", "Mumbai", "0.4 km", "6:00 AM - 10:00 PM (All Day)", "100% Free", "Fresh hygienic vegetarian meals, warm water & resting area", "+91-22-2413-6051", "Tata Memorial Hospital Parel Mumbai"),
                ("Akshaya Patra Elderly Meal Counter", "Victoria Hospital", "Fort Road, KR Market, Bengaluru", "Bengaluru", "0.35 km", "11:30 AM - 3:00 PM & 7:00 PM - 8:30 PM", "₹5 - ₹10 (Free for 65+)", "Soft idli, sambar, rice bath & warm milk for elders", "+91-80-2670-1150", "Victoria Hospital Fort Road Bengaluru"),
                ("Red Cross Jan Aahar Kendra", "Medical College Hospital", "College Street, Near Emergency Block, Kolkata", "Kolkata", "0.15 km", "8:30 AM - 7:30 PM", "Free / ₹15", "Low-salt, low-oil senior citizen meal thali", "+91-33-2241-4900", "Calcutta Medical College College Street Kolkata"),
                ("Satya Sai Charitable Kitchen", "Apollo & General Hospital", "Greams Lane, Thousand Lights, Chennai", "Chennai", "0.5 km", "7:00 AM - 1:30 PM & 6:00 PM - 8:30 PM", "Free", "Soft pongal, curd rice, vegetable stew & drinking water", "+91-44-2829-3333", "Apollo Hospital Greams Road Chennai"),
            ],
        )

    # ---- Query helpers ----
    def get_mode(self) -> Dict[str, Any]:
        return {
            "backend": "Supabase" if self.use_supabase else "Local SQLite",
            "supabase_configured": self.sb.enabled(),
            "last_error": self.last_error,
        }

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        if self.use_supabase:
            rows = self.sb.select("app_users", {"username": f"eq.{username}", "limit": "1"})
            return rows[0] if rows else None
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM app_users WHERE username = ?", (username,)).fetchone()
            return dict(row) if row else None

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if self.use_supabase:
            rows = self.sb.select("app_users", {"id": f"eq.{user_id}", "limit": "1"})
            return rows[0] if rows else None
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM app_users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def get_assigned_doctors_for_patient(self, patient_id: str) -> List[Dict[str, Any]]:
        all_docs = {d["id"]: d for d in self.list_doctors()}
        doc_ids: List[str] = []
        if self.use_supabase:
            rows = self.sb.select("patient_doctors", {"patient_id": f"eq.{patient_id}", "order": "is_primary.desc,id.asc"})
            doc_ids = [r["doctor_id"] for r in rows]
        else:
            with self._conn() as conn:
                rows = conn.execute(
                    "SELECT doctor_id FROM patient_doctors WHERE patient_id = ? ORDER BY is_primary DESC, id ASC",
                    (patient_id,),
                ).fetchall()
                doc_ids = [r["doctor_id"] for r in rows]
        if not doc_ids:
            pat = self.get_user_by_id(patient_id)
            if pat and pat.get("assigned_doctor_id"):
                doc_ids = [pat["assigned_doctor_id"]]
        return [all_docs[did] for did in doc_ids if did in all_docs]

    def set_patient_doctors(self, patient_id: str, doctor_ids: List[str]) -> None:
        clean_ids = []
        for d in doctor_ids:
            if d and d not in clean_ids:
                clean_ids.append(d)
        if not clean_ids:
            return
        primary_id = clean_ids[0]
        now_iso = iso_now()
        if self.use_supabase:
            self.sb.delete("patient_doctors", {"patient_id": f"eq.{patient_id}"})
            for idx, did in enumerate(clean_ids):
                self.sb.insert("patient_doctors", {
                    "patient_id": patient_id,
                    "doctor_id": did,
                    "is_primary": idx == 0,
                    "created_at": now_iso,
                })
            self.sb.update("app_users", {"id": f"eq.{patient_id}"}, {"assigned_doctor_id": primary_id})
            return
        with self._conn() as conn:
            conn.execute("DELETE FROM patient_doctors WHERE patient_id = ?", (patient_id,))
            for idx, did in enumerate(clean_ids):
                conn.execute(
                    "INSERT INTO patient_doctors (patient_id, doctor_id, is_primary, created_at) VALUES (?, ?, ?, ?)",
                    (patient_id, did, 1 if idx == 0 else 0, now_iso),
                )
            conn.execute("UPDATE app_users SET assigned_doctor_id = ? WHERE id = ?", (primary_id, patient_id))

    def register_patient(
        self,
        username: str,
        password: str,
        full_name: str,
        phone: str,
        age: int,
        blood_group: str,
        conditions: str,
        language: str = "en",
        doctor_ids: Optional[List[str]] = None,
        gender: str = "",
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        if self.get_user_by_username(username):
            return None, "Username already exists."
        docs = doctor_ids if doctor_ids else ["doc1"]
        user_id = f"pat_{int(utc_now().timestamp() * 1000) % 10000000}"
        payload = {
            "id": user_id,
            "username": username,
            "password": password,
            "role": "patient",
            "full_name": full_name,
            "phone": phone,
            "language": language,
            "font_scale": "large",
            "assigned_doctor_id": docs[0],
            "age": age,
            "gender": gender,
            "blood_group": blood_group,
            "medical_conditions": conditions,
            "is_active": True if self.use_supabase else 1,
            "created_at": iso_now(),
        }
        if self.use_supabase:
            created = self.sb.insert("app_users", payload)
        else:
            with self._conn() as conn:
                conn.execute(
                    """INSERT INTO app_users (id, username, password, role, full_name, phone, language, font_scale,
                       assigned_doctor_id, age, gender, blood_group, medical_conditions, is_active, created_at)
                       VALUES (:id, :username, :password, :role, :full_name, :phone, :language, :font_scale,
                       :assigned_doctor_id, :age, :gender, :blood_group, :medical_conditions, :is_active, :created_at)""",
                    payload,
                )
            created = payload
        self.set_patient_doctors(user_id, docs)
        return created, ""

    def create_doctor(self, username: str, password: str, full_name: str, phone: str, specialization: str) -> Tuple[Optional[Dict[str, Any]], str]:
        if self.get_user_by_username(username):
            return None, "Username already exists."
        doc_id = f"doc_{int(utc_now().timestamp() * 1000) % 10000000}"
        payload = {
            "id": doc_id,
            "username": username,
            "password": password,
            "role": "doctor",
            "full_name": full_name,
            "phone": phone,
            "language": "en",
            "font_scale": "normal",
            "assigned_doctor_id": "",
            "age": 40,
            "blood_group": "O+",
            "medical_conditions": specialization or "General Physician",
            "is_active": True if self.use_supabase else 1,
            "created_at": iso_now(),
        }
        if self.use_supabase:
            created = self.sb.insert("app_users", payload)
            return created, ""
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO app_users (id, username, password, role, full_name, phone, language, font_scale,
                   assigned_doctor_id, age, blood_group, medical_conditions, is_active, created_at)
                   VALUES (:id, :username, :password, :role, :full_name, :phone, :language, :font_scale,
                   :assigned_doctor_id, :age, :blood_group, :medical_conditions, :is_active, :created_at)""",
                payload,
            )
        return payload, ""

    def toggle_doctor_active(self, doctor_id: str, active: bool) -> None:
        if self.use_supabase:
            self.sb.update("app_users", {"id": f"eq.{doctor_id}"}, {"is_active": active})
            return
        with self._conn() as conn:
            conn.execute("UPDATE app_users SET is_active = ? WHERE id = ?", (1 if active else 0, doctor_id))

    def update_user_preferences(self, user_id: str, language: Optional[str] = None, font_scale: Optional[str] = None) -> None:
        updates: Dict[str, Any] = {}
        if language in ("en", "hi", "kn"):
            updates["language"] = language
        if font_scale in ("normal", "large", "xlarge", "huge"):
            updates["font_scale"] = font_scale
        if not updates:
            return
        if self.use_supabase:
            self.sb.update("app_users", {"id": f"eq.{user_id}"}, updates)
            return
        sets = ", ".join(f"{k} = ?" for k in updates.keys())
        vals = list(updates.values()) + [user_id]
        with self._conn() as conn:
            conn.execute(f"UPDATE app_users SET {sets} WHERE id = ?", vals)

    def list_doctors(self) -> List[Dict[str, Any]]:
        if self.use_supabase:
            rows = self.sb.select("app_users", {"role": "eq.doctor", "order": "full_name.asc"})
            return [{k: v for k, v in r.items() if k != "password"} for r in rows]
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM app_users WHERE role = 'doctor' ORDER BY full_name").fetchall()
            return [{k: v for k, v in dict(r).items() if k != "password"} for r in rows]

    def get_patients_for_doctor(self, doctor_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.use_supabase:
            patients = self.sb.select("app_users", {"role": "eq.patient", "order": "full_name.asc"})
        else:
            with self._conn() as conn:
                rows = conn.execute("SELECT * FROM app_users WHERE role = 'patient' ORDER BY full_name").fetchall()
                patients = [dict(r) for r in rows]

        result = []
        for p in patients:
            assigned_docs = self.get_assigned_doctors_for_patient(p["id"])
            assigned_ids = [d["id"] for d in assigned_docs]
            if doctor_id and doctor_id not in assigned_ids:
                continue
            p_copy = {k: v for k, v in p.items() if k != "password"}
            p_copy["assigned_doctors"] = assigned_docs
            p_copy["assigned_doctor_ids"] = assigned_ids
            p_copy["assigned_doctor_name"] = ", ".join(d["full_name"] for d in assigned_docs) or "Unassigned"
            p_copy["feeling_status"] = self.get_feeling_status(p["id"])
            p_copy["feeling_history"] = self.get_feeling_history(p["id"], limit=5)
            metrics = self.get_health_metrics(p["id"])
            p_copy["metrics"] = metrics
            p_copy["latest_metric"] = metrics[0] if metrics else None
            p_copy["prescriptions"] = self.get_prescriptions(p["id"])
            # Collect active tablets list across prescriptions
            tablets = []
            seen_med = set()
            for rx in p_copy["prescriptions"]:
                for m in rx.get("medicines", []):
                    nm = m.get("name", "")
                    if nm and nm not in seen_med:
                        seen_med.add(nm)
                        tablets.append(m)
            p_copy["tablets"] = tablets
            result.append(p_copy)
        return result

    def assign_doctor(self, patient_id: str, doctor_id: str) -> None:
        self.set_patient_doctors(patient_id, [doctor_id])

    # ---- Feeling Check-in with 6-Hour Lock ----
    def get_feeling_history(self, patient_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        if self.use_supabase:
            return self.sb.select(
                "feeling_checkins",
                {"patient_id": f"eq.{patient_id}", "order": "created_at.desc", "limit": str(limit)},
            )
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM feeling_checkins WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                (patient_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_feeling_status(self, patient_id: str) -> Dict[str, Any]:
        hist = self.get_feeling_history(patient_id, limit=1)
        latest = hist[0] if hist else None

        if not latest:
            return {
                "has_checkin": False,
                "is_locked": False,
                "remaining_seconds": 0,
                "remaining_human": "0m",
                "latest": None,
            }

        now = utc_now()
        locked_until = parse_iso(latest["locked_until"])
        if locked_until and locked_until > now:
            rem_sec = int((locked_until - now).total_seconds())
            hrs = rem_sec // 3600
            mins = (rem_sec % 3600) // 60
            return {
                "has_checkin": True,
                "is_locked": True,
                "remaining_seconds": rem_sec,
                "remaining_human": f"{hrs}h {mins}m",
                "locked_until": latest["locked_until"],
                "latest": latest,
            }
        return {
            "has_checkin": True,
            "is_locked": False,
            "remaining_seconds": 0,
            "remaining_human": "0m",
            "locked_until": latest["locked_until"],
            "latest": latest,
        }

    def submit_feeling(self, patient_id: str, feeling_code: str, feeling_label: str, note: str = "") -> Tuple[bool, Dict[str, Any]]:
        status = self.get_feeling_status(patient_id)
        if status["is_locked"]:
            return False, status

        now = utc_now()
        locked_until = now + timedelta(hours=6)
        payload = {
            "patient_id": patient_id,
            "feeling_code": feeling_code,
            "feeling_label": feeling_label,
            "note": note.strip(),
            "created_at": now.isoformat(),
            "locked_until": locked_until.isoformat(),
        }
        if self.use_supabase:
            self.sb.insert("feeling_checkins", payload)
        else:
            with self._conn() as conn:
                conn.execute(
                    "INSERT INTO feeling_checkins (patient_id, feeling_code, feeling_label, note, created_at, locked_until) VALUES (?, ?, ?, ?, ?, ?)",
                    (payload["patient_id"], payload["feeling_code"], payload["feeling_label"], payload["note"], payload["created_at"], payload["locked_until"]),
                )
        return True, self.get_feeling_status(patient_id)

    # ---- Health Metrics & Appointments ----
    def get_health_metrics(self, patient_id: str) -> List[Dict[str, Any]]:
        if self.use_supabase:
            return self.sb.select("health_metrics", {"patient_id": f"eq.{patient_id}", "order": "recorded_at.desc", "limit": "20"})
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM health_metrics WHERE patient_id = ? ORDER BY id DESC LIMIT 20",
                (patient_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_health_metric(self, patient_id: str, bp_systolic: int, bp_diastolic: int, blood_sugar: Optional[int], heart_rate: Optional[int], notes: str, recorded_by: str = "") -> Dict[str, Any]:
        payload = {
            "patient_id": patient_id,
            "bp_systolic": bp_systolic,
            "bp_diastolic": bp_diastolic,
            "blood_sugar": blood_sugar,
            "heart_rate": heart_rate,
            "notes": notes.strip(),
            "recorded_by": recorded_by,
            "recorded_at": iso_now(),
        }
        if self.use_supabase:
            return self.sb.insert("health_metrics", payload)
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO health_metrics (patient_id, bp_systolic, bp_diastolic, blood_sugar, heart_rate, notes, recorded_by, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (patient_id, bp_systolic, bp_diastolic, blood_sugar, heart_rate, payload["notes"], recorded_by, payload["recorded_at"]),
            )
            payload["id"] = cur.lastrowid
        return payload

    def get_appointments(self, patient_id: Optional[str] = None, doctor_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.use_supabase:
            params: Dict[str, str] = {"order": "id.desc"}
            if patient_id:
                params["patient_id"] = f"eq.{patient_id}"
            if doctor_id:
                params["doctor_id"] = f"eq.{doctor_id}"
            rows = self.sb.select("appointments", params)
        else:
            with self._conn() as conn:
                if patient_id:
                    q = conn.execute("SELECT * FROM appointments WHERE patient_id = ? ORDER BY id DESC", (patient_id,)).fetchall()
                elif doctor_id:
                    q = conn.execute("SELECT * FROM appointments WHERE doctor_id = ? ORDER BY id DESC", (doctor_id,)).fetchall()
                else:
                    q = conn.execute("SELECT * FROM appointments ORDER BY id DESC").fetchall()
                rows = [dict(r) for r in q]
        users_cache: Dict[str, str] = {}
        for r in rows:
            for key, out in (("patient_id", "patient_name"), ("doctor_id", "doctor_name")):
                uid = r.get(key, "")
                if uid not in users_cache:
                    u = self.get_user_by_id(uid)
                    users_cache[uid] = u["full_name"] if u else uid
                r[out] = users_cache[uid]
        return rows

    def create_appointment(self, patient_id: str, doctor_id: str, scheduled_for: str, reason: str, status: str = "Requested", created_by_role: str = "patient", doctor_note: str = "") -> Dict[str, Any]:
        payload = {
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "scheduled_for": scheduled_for.strip(),
            "reason": reason.strip(),
            "status": status,
            "created_by_role": created_by_role,
            "doctor_note": doctor_note.strip(),
            "created_at": iso_now(),
        }
        if self.use_supabase:
            return self.sb.insert("appointments", payload)
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO appointments (patient_id, doctor_id, scheduled_for, reason, status, created_by_role, doctor_note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (patient_id, doctor_id, payload["scheduled_for"], payload["reason"], status, created_by_role, payload["doctor_note"], payload["created_at"]),
            )
            payload["id"] = cur.lastrowid
        return payload

    def update_appointment_status(self, appt_id: int, status: str, doctor_note: str = "") -> None:
        if self.use_supabase:
            self.sb.update("appointments", {"id": f"eq.{appt_id}"}, {"status": status, "doctor_note": doctor_note})
            return
        with self._conn() as conn:
            conn.execute("UPDATE appointments SET status = ?, doctor_note = ? WHERE id = ?", (status, doctor_note, appt_id))

    # ---- Doctor-Patient Chat ----
    def get_doctor_messages(self, patient_id: str, doctor_id: str) -> List[Dict[str, Any]]:
        if self.use_supabase:
            return self.sb.select(
                "doctor_messages",
                {"patient_id": f"eq.{patient_id}", "doctor_id": f"eq.{doctor_id}", "order": "id.asc"},
            )
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM doctor_messages WHERE patient_id = ? AND doctor_id = ? ORDER BY id ASC",
                (patient_id, doctor_id),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_doctor_message(self, patient_id: str, doctor_id: str, sender_id: str, sender_role: str, sender_name: str, message_text: str, via_voice: bool = False) -> Dict[str, Any]:
        payload = {
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "sender_id": sender_id,
            "sender_role": sender_role,
            "sender_name": sender_name,
            "message_text": message_text.strip(),
            "via_voice": bool(via_voice),
            "created_at": iso_now(),
        }
        if self.use_supabase:
            return self.sb.insert("doctor_messages", payload)
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO doctor_messages (patient_id, doctor_id, sender_id, sender_role, sender_name, message_text, via_voice, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (patient_id, doctor_id, sender_id, sender_role, sender_name, payload["message_text"], 1 if via_voice else 0, payload["created_at"]),
            )
            payload["id"] = cur.lastrowid
        return payload

    # ---- Doctor-to-Doctor Peer Chat ----
    def get_doctor_peer_messages(self, doc_a: str, doc_b: str) -> List[Dict[str, Any]]:
        if self.use_supabase:
            rows = self.sb.select("doctor_peer_messages", {"order": "id.asc"})
            return [
                r for r in rows
                if (r["sender_doctor_id"] == doc_a and r["receiver_doctor_id"] == doc_b)
                or (r["sender_doctor_id"] == doc_b and r["receiver_doctor_id"] == doc_a)
            ]
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT * FROM doctor_peer_messages
                   WHERE (sender_doctor_id = ? AND receiver_doctor_id = ?)
                      OR (sender_doctor_id = ? AND receiver_doctor_id = ?)
                   ORDER BY id ASC""",
                (doc_a, doc_b, doc_b, doc_a),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_doctor_peer_message(self, sender_doc_id: str, receiver_doc_id: str, sender_name: str, message_text: str, patient_ref: str = "", via_voice: bool = False) -> Dict[str, Any]:
        payload = {
            "sender_doctor_id": sender_doc_id,
            "receiver_doctor_id": receiver_doc_id,
            "sender_name": sender_name,
            "patient_ref": patient_ref.strip(),
            "message_text": message_text.strip(),
            "via_voice": bool(via_voice),
            "created_at": iso_now(),
        }
        if self.use_supabase:
            return self.sb.insert("doctor_peer_messages", payload)
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO doctor_peer_messages (sender_doctor_id, receiver_doctor_id, sender_name, patient_ref, message_text, via_voice, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sender_doc_id, receiver_doc_id, sender_name, payload["patient_ref"], payload["message_text"], 1 if via_voice else 0, payload["created_at"]),
            )
            payload["id"] = cur.lastrowid
        return payload

    # ---- AI Chatbot ----
    def get_chatbot_messages(self, patient_id: str) -> List[Dict[str, Any]]:
        if self.use_supabase:
            return self.sb.select("chatbot_messages", {"patient_id": f"eq.{patient_id}", "order": "id.asc", "limit": "50"})
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM chatbot_messages WHERE patient_id = ? ORDER BY id ASC LIMIT 50",
                (patient_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_chatbot_message(self, patient_id: str, sender: str, message_text: str, language: str = "en") -> Dict[str, Any]:
        payload = {
            "patient_id": patient_id,
            "sender": sender,
            "message_text": message_text,
            "language": language,
            "created_at": iso_now(),
        }
        if self.use_supabase:
            return self.sb.insert("chatbot_messages", payload)
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO chatbot_messages (patient_id, sender, message_text, language, created_at) VALUES (?, ?, ?, ?, ?)",
                (patient_id, sender, message_text, language, payload["created_at"]),
            )
            payload["id"] = cur.lastrowid
        return payload

    # ---- Prescriptions / Medicine OCR ----
    def get_prescriptions(self, patient_id: str) -> List[Dict[str, Any]]:
        if self.use_supabase:
            rows = self.sb.select("prescriptions", {"patient_id": f"eq.{patient_id}", "order": "id.desc"})
        else:
            with self._conn() as conn:
                q = conn.execute("SELECT * FROM prescriptions WHERE patient_id = ? ORDER BY id DESC", (patient_id,)).fetchall()
                rows = [dict(r) for r in q]
        for r in rows:
            try:
                r["medicines"] = json.loads(r.get("medicines_json") or "[]")
            except Exception:
                r["medicines"] = []
        return rows

    def save_prescription(self, patient_id: str, title: str, raw_ocr_text: str, simplified_summary: str, medicines: List[Dict[str, str]], image_name: str = "", prescribed_by: str = "") -> Dict[str, Any]:
        payload = {
            "patient_id": patient_id,
            "title": title,
            "raw_ocr_text": raw_ocr_text,
            "simplified_summary": simplified_summary,
            "medicines_json": json.dumps(medicines, ensure_ascii=False),
            "image_name": image_name,
            "prescribed_by": prescribed_by,
            "created_at": iso_now(),
        }
        if self.use_supabase:
            res = self.sb.insert("prescriptions", payload)
            res["medicines"] = medicines
            return res
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO prescriptions (patient_id, title, raw_ocr_text, simplified_summary, medicines_json, image_name, prescribed_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (patient_id, title, raw_ocr_text, simplified_summary, payload["medicines_json"], image_name, prescribed_by, payload["created_at"]),
            )
            payload["id"] = cur.lastrowid
        payload["medicines"] = medicines
        return payload

    def delete_prescription(self, patient_id: str, prescription_id: int) -> bool:
        if self.use_supabase:
            filters = {
                "id": f"eq.{prescription_id}",
                "patient_id": f"eq.{patient_id}",
            }
            existing = self.sb.select("prescriptions", {**filters, "limit": "1"})
            if not existing:
                return False
            self.sb.delete("prescriptions", filters)
            return True
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM prescriptions WHERE id = ? AND patient_id = ?",
                (prescription_id, patient_id),
            )
            return cur.rowcount > 0

    # ---- Free Hospital Food ----
    def get_food_facilities(self, query: str = "", city: str = "") -> List[Dict[str, Any]]:
        if self.use_supabase:
            rows = self.sb.select("food_facilities", {"order": "id.asc"})
        else:
            with self._conn() as conn:
                rows = [dict(r) for r in conn.execute("SELECT * FROM food_facilities ORDER BY id ASC").fetchall()]
        q = query.strip().lower()
        c = city.strip().lower()
        filtered = []
        for r in rows:
            if c and c != "all" and c not in r.get("city", "").lower():
                continue
            if q:
                hay = f"{r.get('name','')} {r.get('hospital_nearby','')} {r.get('address','')} {r.get('city','')} {r.get('meal_details','')}".lower()
                if q not in hay:
                    continue
            filtered.append(r)
        return filtered

    def add_food_facility(self, name: str, hospital_nearby: str, address: str, city: str, distance_km: str, timings: str, meal_cost: str, meal_details: str, contact_phone: str, maps_query: str = "") -> Dict[str, Any]:
        payload = {
            "name": name.strip(),
            "hospital_nearby": hospital_nearby.strip(),
            "address": address.strip(),
            "city": city.strip(),
            "distance_km": distance_km.strip() or "0.5 km",
            "timings": timings.strip() or "8:00 AM - 8:00 PM",
            "meal_cost": meal_cost.strip() or "Free",
            "meal_details": meal_details.strip() or "Fresh nutritious meals",
            "contact_phone": contact_phone.strip() or "N/A",
            "maps_query": maps_query.strip() or f"{name.strip()} {address.strip()} {city.strip()}",
        }
        if self.use_supabase:
            return self.sb.insert("food_facilities", payload)
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO food_facilities (name, hospital_nearby, address, city, distance_km, timings, meal_cost, meal_details, contact_phone, maps_query) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (payload["name"], payload["hospital_nearby"], payload["address"], payload["city"], payload["distance_km"], payload["timings"], payload["meal_cost"], payload["meal_details"], payload["contact_phone"], payload["maps_query"]),
            )
            payload["id"] = cur.lastrowid
        return payload

    def update_food_facility(self, facility_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        fields = {
            "name": (data.get("name") or "").strip(),
            "hospital_nearby": (data.get("hospital_nearby") or "").strip(),
            "address": (data.get("address") or "").strip(),
            "city": (data.get("city") or "").strip(),
            "distance_km": (data.get("distance_km") or "0.5 km").strip(),
            "timings": (data.get("timings") or "8:00 AM - 8:00 PM").strip(),
            "meal_cost": (data.get("meal_cost") or "Free").strip(),
            "meal_details": (data.get("meal_details") or "Fresh nutritious meals").strip(),
            "contact_phone": (data.get("contact_phone") or "N/A").strip(),
            "maps_query": (data.get("maps_query") or "").strip(),
        }
        if not fields["maps_query"]:
            fields["maps_query"] = f"{fields['name']} {fields['address']} {fields['city']}"
        if self.use_supabase:
            rows = self.sb.update("food_facilities", {"id": f"eq.{facility_id}"}, fields)
            return rows[0] if rows else None
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE food_facilities SET name = ?, hospital_nearby = ?, address = ?, city = ?, distance_km = ?, timings = ?, meal_cost = ?, meal_details = ?, contact_phone = ?, maps_query = ? WHERE id = ?",
                (
                    fields["name"], fields["hospital_nearby"], fields["address"], fields["city"],
                    fields["distance_km"], fields["timings"], fields["meal_cost"], fields["meal_details"],
                    fields["contact_phone"], fields["maps_query"], facility_id,
                ),
            )
            if cur.rowcount == 0:
                return None
            return {"id": facility_id, **fields}

    def delete_food_facility(self, facility_id: int) -> bool:
        if self.use_supabase:
            existing = self.sb.select("food_facilities", {"id": f"eq.{facility_id}", "limit": "1"})
            if not existing:
                return False
            self.sb.delete("food_facilities", {"id": f"eq.{facility_id}"})
            return True
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM food_facilities WHERE id = ?", (facility_id,))
            return cur.rowcount > 0

    # ---- Emergency 108 Alerts ----
    def trigger_emergency(self, patient_id: str, location_note: str = "Portal SOS Button Pressed") -> List[Dict[str, Any]]:
        patient = self.get_user_by_id(patient_id)
        docs = self.get_assigned_doctors_for_patient(patient_id)
        if not docs:
            d1 = self.get_user_by_id("doc1")
            docs = [d1] if d1 else [{"id": "doc1", "full_name": "Assigned Doctor"}]

        created_alerts = []
        now_iso = iso_now()
        for doc in docs:
            payload = {
                "patient_id": patient_id,
                "patient_name": patient["full_name"] if patient else patient_id,
                "doctor_id": doc["id"],
                "doctor_name": doc["full_name"],
                "emergency_number": "108",
                "location_note": location_note,
                "status": "Active",
                "acknowledged_by": "",
                "created_at": now_iso,
            }
            if self.use_supabase:
                created_alerts.append(self.sb.insert("emergency_alerts", payload))
            else:
                with self._conn() as conn:
                    cur = conn.execute(
                        "INSERT INTO emergency_alerts (patient_id, patient_name, doctor_id, doctor_name, emergency_number, location_note, status, acknowledged_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (payload["patient_id"], payload["patient_name"], payload["doctor_id"], payload["doctor_name"], "108", payload["location_note"], "Active", "", payload["created_at"]),
                    )
                    payload["id"] = cur.lastrowid
                created_alerts.append(payload)
        return created_alerts

    def get_emergency_alerts(self, doctor_id: Optional[str] = None, patient_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.use_supabase:
            params: Dict[str, str] = {"order": "id.desc", "limit": "40"}
            if doctor_id:
                params["doctor_id"] = f"eq.{doctor_id}"
            if patient_id:
                params["patient_id"] = f"eq.{patient_id}"
            return self.sb.select("emergency_alerts", params)
        with self._conn() as conn:
            if doctor_id:
                rows = conn.execute("SELECT * FROM emergency_alerts WHERE doctor_id = ? ORDER BY id DESC LIMIT 40", (doctor_id,)).fetchall()
            elif patient_id:
                rows = conn.execute("SELECT * FROM emergency_alerts WHERE patient_id = ? ORDER BY id DESC LIMIT 40", (patient_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM emergency_alerts ORDER BY id DESC LIMIT 40").fetchall()
            return [dict(r) for r in rows]

    def acknowledge_emergency(self, alert_id: int, actor_name: str) -> None:
        if self.use_supabase:
            self.sb.update("emergency_alerts", {"id": f"eq.{alert_id}"}, {"status": "Acknowledged", "acknowledged_by": actor_name})
            return
        with self._conn() as conn:
            conn.execute("UPDATE emergency_alerts SET status = 'Acknowledged', acknowledged_by = ? WHERE id = ?", (actor_name, alert_id))

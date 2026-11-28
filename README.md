# Arogya AI – Elderly Care Portal

A senior-friendly, voice-assisted healthcare web application built with **HTML, CSS, JavaScript, Python Flask, and Supabase** (with automatic local SQLite fallback), packaged as a standalone Windows executable (`ArogyaAI.exe`).

## Key Features
- **Elderly-Friendly Design**: Large buttons, adjustable text sizes (`Normal`, `Large`, `Extra Large`, `Huge`), high-contrast layout, and responsive **Desktop & Mobile** views (plus an in-app Mobile View preview toggle).
- **Multilingual + Spoken Module Guidance**: English, ಕನ್ನಡ (Kannada), and हिन्दी (Hindi) are the supported language choices for text, chatbot replies, speech input, and spoken output.
- **Login "How are you feeling?" Check-In (6-Hour Lock)**: Every patient login displays the feeling check-in popup, saves the status, and locks it for **6 hours** while displaying the status, timestamp, and lock countdown to the **assigned doctor** and **admin**.
- **Role-Aware AI Assistant & Talk to Doctor**: Patients, doctors, and admins can ask Gemini general or health questions; suggested patient prompts cover vitals, medicines, appointments, doctors, and check-ins. Replies use account-appropriate context. Patient and doctor chat modules support voice typing and spoken playback.
- **Medicine & Reports (OCR + AI)**: Upload a prescription/medicine photo or try the built-in samples to extract text, get Gemini's general medication-purpose explanations, and hear the complete medicine name, timing, purpose, and notes read aloud. Doctors can delete prescription records for their assigned patients.
- **Free Hospital Food**: Searchable directory of free and low-cost meals near major hospitals with timings, distance, and Read Aloud support.
- **Emergency 108 SOS**: Clicking the red **108 SOS** icon immediately alerts the assigned doctor and admin and dials **108** (`tel:108`).

## Demo Accounts
| Role | Username | Password |
| :--- | :--- | :--- |
| Patient | `patient1` | `1234` |
| Patient | `patient2` | `1234` |
| Doctor | `doc1` | `1234` |
| Admin | `admin` | `admin123` |

## Running the Executable
Run `dist/ArogyaAI.exe` — it starts the Flask portal at `http://127.0.0.1:5000` and opens your browser automatically.

## Running from Source on Windows
Open PowerShell in the project folder and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

The app opens at `http://127.0.0.1:5000`. Sign in from the home page and choose Patient, Doctor, or Admin; role-specific sign-in URLs such as `/login/doctor` are also available. Patient vitals are read-only; assigned doctors enter readings from their portal.

## Connecting Supabase
1. Run `supabase_schema.sql` in your Supabase SQL Editor.
2. Either configure `SUPABASE_URL` and `SUPABASE_KEY` in `.env` (see `.env.example`), or sign in as `admin` and enter your Supabase credentials directly in the Admin Control Center. By default, configured Supabase is selected; to use the local database and demo logins instead, set `DATABASE_BACKEND=sqlite` in `.env` and restart the app, or select **Use Local SQLite Demo Mode** in the admin panel. Remove that setting or change it to `auto` to use Supabase again.
3. Connecting Supabase does not copy local SQLite users or demo data. The quick demo accounts are only available in local mode; register a patient account or provision your own admin and doctor accounts in Supabase before signing in. Do not use the demo credentials in production.

## Gemini AI and Languages
Copy `.env.example` to `.env` and set `GEMINI_API_KEY` to a newly generated key. The key must stay private and must not be committed. `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`. Every chatbot question is sent to Gemini, including general and health-related questions; the chatbot reports a setup or service error rather than substituting a canned answer if Gemini is unavailable. Gemini is also used for prescription image OCR and report explanations; AI explanations are informational and should be confirmed with a clinician. If Gemini is not configured, report scanning shows the basic text-extraction summary.

The language selector supports English, Hindi, and Kannada using the app's built-in interface translations; no Google Translate widget is used. Text fields accept Unicode input, and chatbot and prescription explanations use the selected language. Speech input uses the browser's English (India), Hindi, or Kannada speech recognition. Spoken output uses a matching browser voice when available; otherwise, signed-in users can use Gemini TTS (`GEMINI_TTS_MODEL`, default `gemini-3.8-flash-lite-tts`) for all three languages. This fallback needs internet access, a valid Gemini API key with TTS access, and uses Gemini API quota.

## Deploying on Vercel
1. Push this project to GitHub. Keep `.env`, local databases, uploads, virtual environments, and build outputs out of the repository; the root `.gitignore` and `.vercelignore` exclude these local files.
2. Create a Supabase project and run `supabase_schema.sql` in its SQL Editor. Vercel functions have temporary local storage, so this deployment requires a reachable Supabase database; the app fails at startup if Supabase is missing or unavailable.
3. Import the GitHub repository into Vercel. Select the folder containing `app.py` and `requirements.txt` as the root directory. Vercel detects the Flask app and installs its runtime dependencies from `pyproject.toml`; its build script runs `build_vercel.py` to copy static assets into Vercel's `public` directory, and the Flask function serves `/static/...` assets directly.
4. Add these server-side environment variables in the Vercel project settings for Production and Preview: `SUPABASE_URL`, `SUPABASE_KEY`, `FLASK_SECRET_KEY` (a new random value), and `GEMINI_API_KEY`. `GEMINI_MODEL` and `GEMINI_TTS_MODEL` are optional. Redeploy after adding or changing variables. Do not upload `.env` or enter secrets in browser code.
5. Test sign-in, a database-backed update, static CSS/JavaScript, OCR, chat, and speech from the deployed site. The initial Supabase database is separate from local demo SQLite data; create production accounts in Supabase instead of using demo credentials.

The app's admin Supabase-settings form is disabled on Vercel because function files are temporary; manage those credentials in Vercel environment settings. For real patient data, verify that your Vercel/Supabase plans and security configuration satisfy applicable privacy and healthcare requirements before deployment.

## Tests
Run the integration checks with `python test_app.py`.



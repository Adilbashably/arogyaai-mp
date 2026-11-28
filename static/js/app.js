(function () {
  /* ========== STATE ========== */
  const state = {
    user: null,
    lang: localStorage.getItem("arogya_lang") || "en",
    dbBackend: "Local SQLite",
    expectedRole: document.body.dataset.loginRole || "",
    font: localStorage.getItem("arogya_font") || "large",
    activeModule: "my_health",
    activeDocTab: "clinical",
    activeAdminTab: "patients",
    editingFoodId: null,
    selectedFeeling: { code: "good", label: "Feeling Good" },
    pollTimer: null,
    lastDoctorMsgCount: 0,
    lastPeerMsgCount: 0,
    lastActiveAlertIds: new Set(),
    doctorSelectedPatientId: null,
    doctorChatPatientId: null,
    doctorPeerSelectedId: null,
    patientTalkDoctorId: null,
  };
  const OCR_LANGUAGES = {
    en: "eng", hi: "hin", kn: "kan",
  };

  /* ========== HELPERS ========== */
  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: opts.body instanceof FormData ? {} : { "Content-Type": "application/json" },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || "Request failed");
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function t(key) {
    const pack = I18N[state.lang] || I18N.en;
    return pack[key] || I18N.en[key] || key;
  }

  function formatLocalTime(iso) {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    } catch { return iso; }
  }

  function el(id) { return document.getElementById(id); }

  function showEl(id) { el(id) && el(id).classList.remove("hidden"); }
  function hideEl(id) { el(id) && el(id).classList.add("hidden"); }
  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[char]);
  }

  function normalizeGoogleMapsLink(value) {
    try {
      const url = new URL(String(value || "").trim());
      const hostname = url.hostname.toLowerCase();
      if (url.protocol !== "https:" || url.username || url.password) return "";
      if (
        hostname === "maps.app.goo.gl" ||
        /^maps\.google\.[a-z]{2,3}(\.[a-z]{2})?$/.test(hostname)
      ) return url.href;
      if (hostname === "goo.gl" && url.pathname.startsWith("/maps/")) return url.href;
      if (
        /^(www\.)?google\.[a-z]{2,3}(\.[a-z]{2})?$/.test(hostname) &&
        (url.pathname === "/maps" || url.pathname.startsWith("/maps/"))
      ) return url.href;
    } catch { /* Invalid URL; legacy entries use a generated Maps search instead. */ }
    return "";
  }

  function foodMapsUrl(facility) {
    const directLink = normalizeGoogleMapsLink(facility.maps_query);
    if (directLink) return directLink;
    const query = facility.maps_query || `${facility.name}, ${facility.address}, ${facility.city}`;
    return `https://maps.google.com/?q=${encodeURIComponent(query)}`;
  }

  /* ========== LANGUAGE & FONT ========== */
  function applyLanguage(lang) {
    const select = el("langSelect");
    state.lang = [...select.options].some((option) => option.value === lang) ? lang : "en";
    localStorage.setItem("arogya_lang", state.lang);
    select.value = state.lang;
    document.documentElement.lang = state.lang;
    document.documentElement.dir = ["ar", "ur"].includes(state.lang) ? "rtl" : "ltr";
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const k = node.getAttribute("data-i18n");
      const val = t(k);
      if (typeof val === "string") node.textContent = val;
    });
    updateVoiceToggleLabel();
  }

  function applyFontScale(scale) {
    const valid = ["normal", "large", "xlarge", "huge"];
    state.font = valid.includes(scale) ? scale : "large";
    localStorage.setItem("arogya_font", state.font);
    document.body.classList.remove("font-normal", "font-large", "font-xlarge", "font-huge");
    document.body.classList.add(`font-${state.font}`);
    document.querySelectorAll("[data-font]").forEach((btn) =>
      btn.classList.toggle("active", btn.getAttribute("data-font") === state.font)
    );
  }

  function updateVoiceToggleLabel() {
    const btn = el("voiceGuideToggle");
    if (!btn) return;
    const enabled = window.ArogyaVoice.isEnabled();
    btn.classList.toggle("voice-on", enabled);
    btn.innerHTML = `${enabled ? "🔊" : "🔇"} <span>${enabled ? t("voice_on") : t("voice_off")}</span>`;
  }

  function speakModuleGuide(moduleKey, force = false) {
    const pack = I18N[state.lang] || I18N.en;
    const guide = (pack.guides && pack.guides[moduleKey]) || (I18N.en.guides && I18N.en.guides[moduleKey]);
    if (guide) window.ArogyaVoice.speakText(guide, state.lang, force);
  }

  /* ========== VOICE WIDGET (SHRINK / EXPAND) ========== */
  function wireSpeechWidget() {
    const banner = el("speechBanner");
    const shrinkBtn = el("shrinkSpeechBtn");
    const compactIcon = el("speechCompactIcon");
    const toggleArea = el("speechToggleArea");

    if (shrinkBtn) shrinkBtn.onclick = (event) => {
      event.stopPropagation();
      window.ArogyaVoice.setShrunk(true);
    };
    if (compactIcon) compactIcon.onclick = () => window.ArogyaVoice.setShrunk(false);
    if (toggleArea) toggleArea.onclick = () => window.ArogyaVoice.setShrunk(!window.ArogyaVoice.isShrunk());

    if (el("replayGuideBtn")) el("replayGuideBtn").onclick = () => window.ArogyaVoice.replayLast();
    if (el("stopSpeechBtn")) el("stopSpeechBtn").onclick = () => window.ArogyaVoice.stopSpeaking();
  }

  /* ========== VIEW SWITCHING ========== */
  function showHomeView() {
    hideEl("authView");
    hideEl("patientView");
    hideEl("doctorView");
    hideEl("adminView");
    showEl("homeView");
    el("navHomeBtn").classList.add("active");
    el("navLoginBtn").classList.remove("active");
    hideEl("logoutBtn");
    state.expectedRole = "";
    el("loginRoleSelect").value = "";
    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
  }

  function showAuthView(tab = "login", role = state.expectedRole) {
    state.expectedRole = role || "";
    el("loginRoleSelect").value = state.expectedRole;
    hideEl("homeView");
    hideEl("patientView");
    hideEl("doctorView");
    hideEl("adminView");
    showEl("authView");
    el("navLoginBtn").classList.add("active");
    el("navHomeBtn").classList.remove("active");
    const roleNames = { patient: "Patient", doctor: "Doctor", admin: "Admin" };
    const authTabs = document.querySelector(".auth-tabs");
    const allowRegister = !state.expectedRole || state.expectedRole === "patient";
    authTabs.classList.toggle("hidden", !allowRegister);
    el("tabRegisterBtn").classList.toggle("hidden", !allowRegister);
    el("authRoleTitle").textContent = state.expectedRole
      ? `${roleNames[state.expectedRole]} Sign In`
      : "Sign In to Arogya AI";
    el("authRoleDesc").textContent = state.expectedRole
      ? `Sign in to your ${roleNames[state.expectedRole].toLowerCase()} portal.`
      : "Patient, Doctor, and Admin Portal Login";
    document.querySelectorAll(".demo-chip").forEach((button) => {
      button.classList.toggle("hidden", !!state.expectedRole && button.dataset.role !== state.expectedRole);
    });
    if (tab === "register" && allowRegister) {
      el("tabRegisterBtn").classList.add("active");
      el("tabLoginBtn").classList.remove("active");
      showEl("registerForm");
      hideEl("loginForm");
    } else {
      el("tabLoginBtn").classList.add("active");
      el("tabRegisterBtn").classList.remove("active");
      showEl("loginForm");
      hideEl("registerForm");
    }

  }

  function updateDemoLoginNotice() {
    const cloudDatabase = state.dbBackend === "Supabase";
    if (el("cloudLoginNotice")) el("cloudLoginNotice").classList.toggle("hidden", !cloudDatabase);
  }

  function showRoleLogin(role, tab = "login") {
    window.history.pushState({}, "", `/login/${role}`);
    showAuthView(tab, role);
  }

  function showGenericLogin() {
    window.history.pushState({}, "", "/login");
    showAuthView("login", "");
  }

  function showHomeRoute() {
    window.history.pushState({}, "", "/");
    showHomeView();
    speakHomeWelcome();
  }

  function speakHomeWelcome() {
    if (window.ArogyaVoice.isEnabled() && !el("homeView").classList.contains("hidden")) {
      window.ArogyaVoice.speakText(t("welcome_speech"), state.lang);
    }
  }

  function showPortalForUser(user, fromLogin = false) {
    state.user = user;
    if (user.language && user.language !== state.lang) applyLanguage(user.language);
    if (user.font_scale && user.font_scale !== state.font) applyFontScale(user.font_scale);

    hideEl("homeView");
    hideEl("authView");
    hideEl("patientView");
    hideEl("doctorView");
    hideEl("adminView");
    showEl("logoutBtn");
    hideEl("navHomeBtn");
    hideEl("navLoginBtn");
    el("navHomeBtn").classList.remove("active");
    el("navLoginBtn").classList.remove("active");

    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }

    if (user.role === "patient") {
      showEl("patientView");
      el("patientWelcomeName").textContent = `${user.full_name} (Age ${user.age || 70})`;
      renderFeelingBadge(user.feeling_status);
      selectPatientModule("my_health", !fromLogin);
      loadPatientAllData();
      if (fromLogin) openFeelingModal(user.feeling_status);
      state.pollTimer = setInterval(pollPatientUpdates, 5000);
    } else if (user.role === "doctor") {
      showEl("doctorView");
      el("doctorWelcomeName").textContent = `${user.full_name} — Doctor Portal`;
      selectDocTab("clinical");
      loadDoctorDashboard();
      speakModuleGuide("doctor_portal");
      state.pollTimer = setInterval(() => loadDoctorDashboard(true), 4000);
    } else {
      showEl("adminView");
      el("adminWelcomeName").textContent = `${user.full_name} — Admin Control`;
      selectAdminTab("patients");
      loadAdminDashboard();
      speakModuleGuide("admin_portal");
      state.pollTimer = setInterval(() => loadAdminDashboard(true), 4000);
    }
  }

  function logoutUI() {
    state.user = null;
    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
    window.ArogyaVoice.stopSpeaking();
    hideEl("patientView");
    hideEl("doctorView");
    hideEl("adminView");
    hideEl("logoutBtn");
    showEl("navHomeBtn");
    showEl("navLoginBtn");
    showHomeRoute();
  }

  /* ========== FEELING CHECK-IN ========== */
  function renderFeelingBadge(fs) {
    const node = el("feelingBadgeLine");
    if (!node) return;
    if (!fs || !fs.latest) {
      node.innerHTML = `<span class="badge badge-okay">Pending Today's Feeling Check-In</span>`;
      return;
    }
    const code = fs.latest.feeling_code || "good";
    const lockTxt = fs.is_locked
      ? `<span class="badge badge-lock">🔒 Locked (${fs.remaining_human} left)</span>`
      : `<span class="badge badge-good">Unlocked — Tap Daily Check-In</span>`;
    node.innerHTML = `<span class="badge badge-${code}">${fs.latest.feeling_label}</span> ${lockTxt} <small>• ${formatLocalTime(fs.latest.created_at)}</small>`;
  }

  function openFeelingModal(fs) {
    const modal = el("feelingModal");
    el("feelingError").classList.add("hidden");
    modal.classList.remove("hidden");
    if (fs && fs.is_locked && fs.latest) {
      hideEl("feelingUnlockedBody");
      showEl("feelingLockedBody");
      el("feelingLockedSummary").textContent =
        `Saved: "${fs.latest.feeling_label}"${fs.latest.note ? " — " + fs.latest.note : ""} (${formatLocalTime(fs.latest.created_at)})`;
      el("feelingLockedCountdown").textContent =
        `Shared with your doctor & admin. Locked for ${fs.remaining_human} more.`;
      window.ArogyaVoice.speakText(
        `Your feeling is saved as ${fs.latest.feeling_label}, locked for ${fs.remaining_human}.`,
        state.lang
      );
    } else {
      hideEl("feelingLockedBody");
      showEl("feelingUnlockedBody");
      speakModuleGuide("feeling_modal");
    }
  }

  /* ========== PATIENT MODULES ========== */
  function selectPatientModule(modKey, speakGuide = true) {
    state.activeModule = modKey;
    document.querySelectorAll(".module-card, .mob-nav-btn").forEach((btn) =>
      btn.classList.toggle("active", btn.getAttribute("data-module") === modKey)
    );
    document.querySelectorAll(".module-panel").forEach((p) => p.classList.add("hidden"));
    const target = el(`panel_${modKey}`);
    if (target) target.classList.remove("hidden");
    if (speakGuide) speakModuleGuide(modKey, true);
    if (modKey === "my_health") loadHealthModule();
    if (modKey === "ai_chatbot") loadChatbotMessages();
    if (modKey === "talk_doctor") loadPatientDoctorChat();
    if (modKey === "medicine_reports") loadPrescriptions();
    if (modKey === "hospital_food") loadFoodFacilities();
  }

  async function loadPatientAllData() {
    await Promise.all([loadHealthModule(), loadChatbotMessages(), loadPatientDoctorChat(), loadPrescriptions(), loadFoodFacilities()]);
  }

  async function pollPatientUpdates() {
    if (!state.user || state.user.role !== "patient") return;
    try {
      const fs = await api("/api/feeling");
      renderFeelingBadge(fs);
      if (state.activeModule === "talk_doctor") await loadPatientDoctorChat(true);
    } catch (_) {}
  }

  /* ========== MY HEALTH ========== */
  async function loadHealthModule() {
    try {
      const data = await api("/api/health");
      const doc = data.doctor;
      const pat = data.patient;
      const doctors = data.doctors || (doc ? [doc] : []);
      const latestMetric = data.metrics && data.metrics.length ? data.metrics[0] : null;

      // Populate doctor select for appointment booking
      const apptSel = el("apptDoctorSelect");
      if (apptSel) {
        apptSel.innerHTML = doctors.map((d) => `<option value="${d.id}">${d.full_name}</option>`).join("") ||
          `<option value="">No doctor assigned yet</option>`;
      }

      // Populate patient talk-doctor select
      const talkSel = el("patientTalkDoctorSelect");
      if (talkSel && doctors.length) {
        talkSel.innerHTML = doctors.map((d) =>
          `<option value="${d.id}" ${d.id == state.patientTalkDoctorId ? "selected" : ""}>${d.full_name}</option>`
        ).join("");
        if (!state.patientTalkDoctorId) state.patientTalkDoctorId = doctors[0].id;
      }

      el("assignedDoctorCard").innerHTML = doctors.length
        ? doctors.map((d) => `
          <div class="item-row">
            <strong>${d.full_name}</strong>
            <small>${d.medical_conditions || "Senior Physician"}</small>
            <small>📞 ${d.phone || "Available via Portal"}</small>
          </div>`).join("") +
          `<button type="button" class="secondary-btn" id="jumpToTalkDocBtn">🩺 Message / Speak to Doctor</button>`
        : "<p>Doctor will be assigned soon.</p>";

      const jumpBtn = el("jumpToTalkDocBtn");
      if (jumpBtn) jumpBtn.onclick = () => selectPatientModule("talk_doctor", true);

      el("patientProfileCard").innerHTML = pat
        ? `<p><strong>Name:</strong> ${pat.full_name}</p>
           <p><strong>Age:</strong> ${pat.age} yrs &nbsp;|&nbsp; <strong>${t("gender_label")}:</strong> ${pat.gender ? t(`gender_${pat.gender}`) : "—"} &nbsp;|&nbsp; <strong>Blood Group:</strong> ${pat.blood_group || "—"}</p>
           <p><strong>Conditions:</strong> ${pat.medical_conditions || "None listed"}</p>`
        : "";

      el("patientLatestVitals").innerHTML = latestMetric
        ? `<div class="report-kpi"><span>Blood pressure</span><strong>${latestMetric.bp_systolic}/${latestMetric.bp_diastolic}</strong><small>mmHg</small></div>
           <div class="report-kpi"><span>Blood sugar</span><strong>${latestMetric.blood_sugar == null ? "—" : escapeHtml(latestMetric.blood_sugar)}</strong><small>mg/dL</small></div>
           <div class="report-kpi"><span>Heart rate</span><strong>${latestMetric.heart_rate == null ? "—" : escapeHtml(latestMetric.heart_rate)}</strong><small>bpm</small></div>
           <small class="vitals-recorded">Updated by ${escapeHtml(latestMetric.recorded_by || "your doctor")} • ${formatLocalTime(latestMetric.recorded_at)}</small>`
        : "<p>Your doctor has not recorded vitals yet.</p>";

      el("healthMetricsList").innerHTML = data.metrics && data.metrics.length
        ? data.metrics.map((m) =>
            `<div class="item-row">
              <strong>BP: ${m.bp_systolic}/${m.bp_diastolic} mmHg ${m.blood_sugar ? `• Sugar: ${m.blood_sugar} mg/dL` : ""} ${m.heart_rate ? `• HR: ${m.heart_rate} bpm` : ""}</strong>
              <small>${m.notes || "Regular check"} • ${formatLocalTime(m.recorded_at)}</small>
            </div>`).join("")
        : "<p>No readings yet.</p>";

      el("appointmentsList").innerHTML = data.appointments && data.appointments.length
        ? data.appointments.map((a) =>
            `<div class="item-row">
              <strong>${a.scheduled_for} — ${a.reason}</strong>
              <small>With ${a.doctor_name} • <span class="badge badge-${a.status === 'Confirmed' ? 'good' : 'okay'}">${a.status}</span></small>
              ${a.doctor_note ? `<small><em>Note: ${a.doctor_note}</em></small>` : ""}
            </div>`).join("")
        : "<p>No appointments scheduled.</p>";
    } catch (e) { console.error(e); }
  }

  /* ========== AI CHATBOT ========== */
  async function loadChatbotMessages(messagesId = "chatbotMessages", errorId = "") {
    try {
      const data = await api("/api/chatbot");
      const box = el(messagesId);
      const msgs = data.messages || [];
      if (!msgs.length) {
        box.innerHTML = `<div class="chat-bubble other"><div class="chat-meta"><strong>Arogya AI</strong></div>
          <div>Hello! Ask a question by typing or using voice.</div></div>`;
        return;
      }
      box.innerHTML = msgs.map((m) =>
        `<div class="chat-bubble ${m.sender === "bot" ? "other" : "me"}">
          <div class="chat-meta">
            <strong>${m.sender === "bot" ? "Arogya AI" : "You"}</strong>
            <button type="button" class="mini-btn speak-msg-btn" data-say="${escapeHtml(encodeURIComponent(m.message_text))}">🔊 Listen</button>
          </div>
          <div>${escapeHtml(m.message_text)}</div>
        </div>`).join("");
      box.scrollTop = box.scrollHeight;
      box.querySelectorAll(".speak-msg-btn").forEach((b) =>
        b.onclick = () => window.ArogyaVoice.speakText(decodeURIComponent(b.dataset.say), state.lang, true)
      );
      if (errorId) hideEl(errorId);
    } catch (error) {
      if (errorId) {
        el(errorId).textContent = error.message;
        showEl(errorId);
      } else {
        console.error(error);
      }
    }
  }

  async function sendChatbotQuestion(text, messagesId = "chatbotMessages", autoSpeakId = "botAutoSpeak", errorId = "") {
    if (!text.trim()) return;
    if (errorId) hideEl(errorId);
    try {
      const res = await api("/api/chatbot", {
        method: "POST",
        body: JSON.stringify({ message_text: text, language: state.lang }),
      });
      await loadChatbotMessages(messagesId, errorId);
      if (!res.ai_available && errorId) {
        el(errorId).textContent = res.bot_message
          ? res.bot_message.message_text
          : "Gemini could not answer this query. Check the API key, model, quota, and connection.";
        showEl(errorId);
      }
      if (el(autoSpeakId).checked && res.bot_message)
        window.ArogyaVoice.speakText(res.bot_message.message_text, state.lang);
    } catch (error) {
      if (errorId) {
        el(errorId).textContent = error.message;
        showEl(errorId);
      } else {
        throw error;
      }
    }
  }

  function bindChatbot(formId, micId, inputId, messagesId, autoSpeakId, errorId) {
    const form = el(formId);
    const input = el(inputId);
    form.onsubmit = async (event) => {
      event.preventDefault();
      const message = input.value.trim();
      input.value = "";
      await sendChatbotQuestion(message, messagesId, autoSpeakId, errorId);
    };
    el(micId).onclick = () => window.ArogyaVoice.startSpeechToText(
      el(micId),
      input,
      state.lang,
      (spoken) => sendChatbotQuestion(spoken, messagesId, autoSpeakId, errorId)
    );
  }

  /* ========== TALK TO DOCTOR (PATIENT SIDE) ========== */
  async function loadPatientDoctorChat(fromPoll = false) {
    try {
      const docId = state.patientTalkDoctorId || "";
      const data = await api(`/api/doctor-chat${docId ? "?doctor_id=" + encodeURIComponent(docId) : ""}`);
      if (data.doctor) {
        el("talkDoctorHeaderName").textContent =
          `Connected with ${data.doctor.full_name} (${data.doctor.phone || "Available"})`;
      }
      const msgs = data.messages || [];
      const box = el("patientDoctorMessages");
      box.innerHTML = msgs.length
        ? msgs.map((m) =>
            `<div class="chat-bubble ${m.sender_role === "patient" ? "me" : "other"}">
              <div class="chat-meta">
                <strong>${escapeHtml(m.sender_name)} ${m.via_voice ? "🎤" : ""}</strong>
                <button type="button" class="mini-btn speak-msg-btn" data-say="${escapeHtml(encodeURIComponent(m.message_text))}">🔊 Listen</button>
              </div>
              <div>${escapeHtml(m.message_text)}</div>
              <small>${formatLocalTime(m.created_at)}</small>
            </div>`).join("")
        : "<p>Send a voice or text message to your doctor below.</p>";
      box.scrollTop = box.scrollHeight;
      box.querySelectorAll(".speak-msg-btn").forEach((b) =>
        b.onclick = () => window.ArogyaVoice.speakText(decodeURIComponent(b.dataset.say), state.lang, true)
      );
      if (fromPoll && msgs.length > state.lastDoctorMsgCount && msgs.length > 0) {
        const latest = msgs[msgs.length - 1];
        if (latest.sender_role === "doctor" && el("docAutoSpeak").checked)
          window.ArogyaVoice.speakText(`${latest.sender_name} says: ${latest.message_text}`, state.lang, true);
      }
      state.lastDoctorMsgCount = msgs.length;
    } catch (e) { console.error(e); }
  }

  /* ========== MEDICINE & REPORTS OCR ========== */
  async function runClientTesseract(fileOrUrl, language = state.lang) {
    if (!window.Tesseract) return "";
    const prog = el("ocrProgress");
    prog.textContent = "Running OCR text scan on image...";
    try {
      const result = await window.Tesseract.recognize(fileOrUrl, OCR_LANGUAGES[language] || "eng", {
        logger: (m) => {
          if (m.status === "recognizing text")
            prog.textContent = `Scanning... ${Math.round((m.progress || 0) * 100)}%`;
        },
      });
      prog.textContent = "OCR scan complete!";
      return (result.data && result.data.text ? result.data.text : "").trim();
    } catch {
      prog.textContent = "Using smart prescription parser...";
      return "";
    }
  }

  async function loadPrescriptions() {
    try {
      const data = await api("/api/prescriptions");
      const list = el("prescriptionsList");
      list.innerHTML = (data.prescriptions || []).map((p) => {
        const medsHtml = (p.medicines || []).map((m) =>
          `<div class="item-row">
            <strong>💊 ${escapeHtml(m.name)}</strong>
            <div><strong>Purpose:</strong> ${escapeHtml(m.purpose)}</div>
            <div><strong>When to take:</strong> ${escapeHtml(m.timing)}</div>
            <div><small>⚠️ ${escapeHtml(m.warning)}</small></div>
          </div>`).join("");
        return `<div class="info-card">
          <div class="modal-header">
            <h3>📄 ${escapeHtml(p.title)}</h3>
            <button type="button" class="mini-btn speak-presc-btn" data-say="${escapeHtml(encodeURIComponent(p.simplified_summary))}">🔊 ${t("read_aloud")}</button>
          </div>
          <p>${escapeHtml(p.simplified_summary)}</p>
          <div class="list-stack">${medsHtml}</div>
        </div>`;
      }).join("");
      list.querySelectorAll(".speak-presc-btn").forEach((b) =>
        b.onclick = () => window.ArogyaVoice.speakText(decodeURIComponent(b.dataset.say), state.lang, true)
      );
    } catch (e) { console.error(e); }
  }

  /* ========== FREE HOSPITAL FOOD ========== */
  async function loadFoodFacilities() {
    const q = el("foodSearchInput") ? el("foodSearchInput").value : "";
    const city = el("foodCitySelect") ? el("foodCitySelect").value : "all";
    try {
      const data = await api(`/api/food?q=${encodeURIComponent(q)}&city=${encodeURIComponent(city)}`);
      const box = el("foodList");
      const items = data.facilities || [];

      // Auto-populate city select
      const cityEl = el("foodCitySelect");
      if (cityEl && items.length) {
        const cities = [...new Set(items.map((f) => f.city).filter(Boolean))];
        const curVal = cityEl.value;
        cityEl.innerHTML = `<option value="all">All Cities</option>` +
          cities.map((c) => `<option value="${c}" ${c === curVal ? "selected" : ""}>${c}</option>`).join("");
      }

      box.innerHTML = items.length
        ? items.map((f) => {
          const mapsUrl = foodMapsUrl(f);
          const speech = `${f.name}, near ${f.hospital_nearby} in ${f.city}. Cost: ${f.meal_cost}. Timings: ${f.timings}. Meals: ${f.meal_details}. Address: ${f.address}.`;
          return `<div class="info-card">
            <div class="modal-header">
              <h3>🍲 ${f.name}</h3>
              <button type="button" class="mini-btn speak-food-btn" data-say="${escapeHtml(encodeURIComponent(speech))}">🔊 ${t("read_aloud")}</button>
            </div>
            <p><strong>Hospital:</strong> ${f.hospital_nearby} (${f.distance_km || "Nearby"})</p>
            <p><strong>Cost:</strong> <span class="badge badge-good">${f.meal_cost}</span></p>
            <p><strong>Timings:</strong> ${f.timings}</p>
            <p><strong>Meals:</strong> ${f.meal_details}</p>
            <p><strong>Address:</strong> ${f.address}, ${f.city}</p>
            <div class="food-action-row">
              <a href="tel:${f.contact_phone}" class="secondary-btn">📞 Call ${f.contact_phone}</a>
              <a href="${escapeHtml(mapsUrl)}" target="_blank" rel="noopener noreferrer" class="gmaps-btn">📍 Navigate in Google Maps</a>
            </div>
          </div>`;
        }).join("")
        : "<p>No matching hospital food centers found.</p>";

      box.querySelectorAll(".speak-food-btn").forEach((b) =>
        b.onclick = () => window.ArogyaVoice.speakText(decodeURIComponent(b.dataset.say), state.lang, true)
      );
    } catch (e) { console.error(e); }
  }

  /* ========== EMERGENCY SOS ========== */
  async function triggerEmergencySOS() {
    window.ArogyaVoice.playEmergencyTone();
    let msg = "Emergency alert sent to your Doctor & Admin. Calling 108 Ambulance now.";
    if (state.user) {
      try {
        const res = await api("/api/emergency", {
          method: "POST",
          body: JSON.stringify({ location_note: "Patient clicked Emergency 108 SOS button" }),
        });
        msg = res.message || msg;
      } catch (e) { console.error(e); }
    }
    el("emergencyModalText").textContent = msg;
    el("emergencyModal").classList.remove("hidden");
    window.ArogyaVoice.speakText(msg, state.lang, true);
    try { window.location.href = "tel:108"; } catch (_) {}
  }

  /* ========== EMERGENCY BANNER ========== */
  function renderEmergencyBanner(containerId, alerts, refreshFn) {
    const active = (alerts || []).filter((a) => a.status === "Active");
    const node = el(containerId);
    if (!node) return;
    if (!active.length) { node.classList.add("hidden"); node.innerHTML = ""; return; }
    node.classList.remove("hidden");
    node.innerHTML = active.map((a) =>
      `<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
        <div>
          <strong>🚨 EMERGENCY SOS: ${a.patient_name}</strong>
          <div>Called 108 • ${a.location_note} • ${formatLocalTime(a.created_at)}</div>
        </div>
        <button type="button" class="primary-btn ack-sos-btn" data-id="${a.id}">Acknowledge Alert</button>
      </div>`).join("");
    node.querySelectorAll(".ack-sos-btn").forEach((b) =>
      b.onclick = async () => { await api(`/api/emergency/${b.dataset.id}/ack`, { method: "POST" }); refreshFn(); }
    );
    active.forEach((a) => {
      if (!state.lastActiveAlertIds.has(a.id)) {
        state.lastActiveAlertIds.add(a.id);
        window.ArogyaVoice.playEmergencyTone();
        window.ArogyaVoice.speakText(`Emergency alert! ${a.patient_name} triggered SOS 108.`, state.lang, true);
      }
    });
  }

  /* ========== DOCTOR TAB SWITCHING ========== */
  function selectDocTab(tabKey) {
    state.activeDocTab = tabKey;
    document.querySelectorAll("[data-doctab]").forEach((btn) =>
      btn.classList.toggle("active", btn.getAttribute("data-doctab") === tabKey)
    );
    document.querySelectorAll(".doc-tab-panel").forEach((p) => p.classList.add("hidden"));
    const target = el(`doctab_${tabKey}`);
    if (target) target.classList.remove("hidden");
  }

  /* ========== DOCTOR DASHBOARD ========== */
  async function loadDoctorDashboard(fromPoll = false) {
    try {
      const data = await api("/api/doctor/dashboard");
      renderEmergencyBanner("doctorEmergencyBanner", data.alerts, loadDoctorDashboard);

      const patients = data.patients || [];
      const otherDocs = data.other_doctors || [];

      // Populate clinical patient select
      const clinSel = el("doctorClinicalPatientSelect");
      if (clinSel) {
        if (!state.doctorSelectedPatientId && patients.length) state.doctorSelectedPatientId = patients[0].id;
        clinSel.innerHTML = patients.map((p) =>
          `<option value="${p.id}" ${p.id == state.doctorSelectedPatientId ? "selected" : ""}>${p.full_name} (Age ${p.age})</option>`
        ).join("");
      }

      // Populate chat-patient select
      const chatSel = el("doctorChatPatientSelect");
      if (chatSel) {
        if (!state.doctorChatPatientId && patients.length) state.doctorChatPatientId = patients[0].id;
        chatSel.innerHTML = patients.map((p) =>
          `<option value="${p.id}" ${p.id == state.doctorChatPatientId ? "selected" : ""}>${p.full_name}</option>`
        ).join("");
      }

      // Populate book-appointment patient select
      const bookSel = el("docBookApptPatient");
      if (bookSel) {
        bookSel.innerHTML = patients.map((p) =>
          `<option value="${p.id}">${p.full_name}</option>`
        ).join("");
      }

      // Populate peer-doctor select
      const peerSel = el("doctorPeerSelect");
      if (peerSel && otherDocs.length) {
        if (!state.doctorPeerSelectedId) state.doctorPeerSelectedId = otherDocs[0].id;
        peerSel.innerHTML = otherDocs.map((d) =>
          `<option value="${d.id}" ${d.id == state.doctorPeerSelectedId ? "selected" : ""}>${d.full_name}</option>`
        ).join("");
      }

      // Clinical: patient details cards (overview list)
      el("doctorPatientsList").innerHTML = patients.map((p) => {
        const fs = p.feeling_status || {};
        const latest = fs.latest;
        const badge = latest
          ? `<span class="badge badge-${latest.feeling_code}">${latest.feeling_label}</span>`
          : `<span class="badge badge-okay">No Check-In Yet</span>`;
        const lock = fs.is_locked
          ? `<span class="badge badge-lock">🔒 ${fs.remaining_human}</span>`
          : `<span>Unlocked</span>`;
        const vitals = p.latest_metric
          ? `BP: ${p.latest_metric.bp_systolic}/${p.latest_metric.bp_diastolic} • Sugar: ${p.latest_metric.blood_sugar || "—"}`
          : "No vitals yet";
        const gender = p.gender ? t(`gender_${p.gender}`) : "—";
        return `<div class="item-row">
          <strong>${p.full_name} (Age ${p.age})</strong>
          <small>${t("gender_label")}: ${escapeHtml(gender)}</small>
          <div>${badge} ${lock}</div>
          ${latest && latest.note ? `<div><em>"${latest.note}"</em></div>` : ""}
          <small>${vitals}</small>
        </div>`;
      }).join("");

      // If a patient is selected update clinical detail panels
      if (state.doctorSelectedPatientId) {
        await loadDoctorPatientDetail(patients);
      }

      // Doctor chat (patient tab)
      if (state.doctorChatPatientId && state.activeDocTab === "chat_patient") {
        await loadDoctorPatientChat(fromPoll);
      }

      // Peer chat
      if (state.doctorPeerSelectedId && state.activeDocTab === "chat_peer") {
        await loadDoctorPeerChat(fromPoll);
      }

      // Appointments
      el("doctorAppointmentsList").innerHTML = (data.appointments || []).map((a) =>
        `<div class="item-row">
          <strong>${a.patient_name} — ${a.scheduled_for}</strong>
          <small>${a.reason} • <span class="badge badge-${a.status === 'Confirmed' ? 'good' : 'okay'}">${a.status}</span></small>
          ${a.doctor_note ? `<small>Note: ${a.doctor_note}</small>` : ""}
          ${a.status === "Requested" ? `
            <div style="margin-top:6px;display:flex;gap:8px;">
              <button class="primary-btn appt-accept-btn" data-id="${a.id}">✅ Accept</button>
              <button class="secondary-btn appt-decline-btn" data-id="${a.id}">❌ Decline</button>
            </div>` : ""}
        </div>`).join("") || "<p>No appointments.</p>";

      el("doctorAppointmentsList").querySelectorAll(".appt-accept-btn").forEach((b) =>
        b.onclick = async () => {
          await api(`/api/appointments/${b.dataset.id}/status`, { method: "POST", body: JSON.stringify({ status: "Confirmed" }) });
          loadDoctorDashboard();
        }
      );
      el("doctorAppointmentsList").querySelectorAll(".appt-decline-btn").forEach((b) =>
        b.onclick = async () => {
          await api(`/api/appointments/${b.dataset.id}/status`, { method: "POST", body: JSON.stringify({ status: "Cancelled" }) });
          loadDoctorDashboard();
        }
      );

    } catch (e) { console.error(e); }
  }

  async function loadDoctorPatientDetail(patients) {
    const p = patients.find((x) => String(x.id) === String(state.doctorSelectedPatientId));
    if (!p) return;
    // Feeling
    const fs = p.feeling_status || {};
    const latest = fs.latest;
    el("docSelectedFeelingBox").innerHTML = latest
      ? `<div class="item-row">
          <span class="badge badge-${latest.feeling_code}">${latest.feeling_label}</span>
          ${fs.is_locked ? `<span class="badge badge-lock">🔒 ${fs.remaining_human}</span>` : "<span>Unlocked</span>"}
          ${latest.note ? `<div><em>"${latest.note}"</em></div>` : ""}
          <small>${formatLocalTime(latest.created_at)}</small>
        </div>`
      : "<p>No daily check-in yet from this patient.</p>";

    // Metrics
    el("docSelectedMetricsList").innerHTML = p.metrics && p.metrics.length
      ? p.metrics.map((m) =>
          `<div class="item-row">
            <strong>BP: ${m.bp_systolic}/${m.bp_diastolic} mmHg ${m.blood_sugar ? `• Sugar: ${m.blood_sugar}` : ""} ${m.heart_rate ? `• HR: ${m.heart_rate}` : ""}</strong>
            <small>${m.notes || ""} • ${formatLocalTime(m.recorded_at)} ${m.recorded_by ? `• By: ${m.recorded_by}` : ""}</small>
          </div>`).join("")
      : "<p>No vitals recorded yet.</p>";

    // Tablets / prescriptions
    const tabletList = el("docSelectedTabletsList");
    tabletList.innerHTML = p.prescriptions && p.prescriptions.length
      ? p.prescriptions.map((rx) => {
          const medsHtml = (rx.medicines || []).map((m) =>
            `<div><strong>💊 ${escapeHtml(m.name)}</strong> — ${escapeHtml(m.timing)} | ${escapeHtml(m.purpose)}
              ${m.warning ? `<small>Note: ${escapeHtml(m.warning)}</small>` : ""}</div>`
          ).join("");
          return `<div class="item-row">
            <div class="modal-header">
              <strong>📄 ${escapeHtml(rx.title)}</strong>
              <button type="button" class="mini-btn danger-outline delete-prescription-btn" data-id="${escapeHtml(rx.id)}">🗑 Delete record</button>
            </div>
            ${medsHtml}
            <small>${formatLocalTime(rx.created_at)}</small>
          </div>`;
        }).join("")
      : "<p>No prescriptions/tablets recorded for this patient.</p>";
    tabletList.querySelectorAll(".delete-prescription-btn").forEach((button) =>
      button.onclick = async () => {
        if (!window.confirm("Delete this prescription record for the selected patient?")) return;
        try {
          await api(
            `/api/prescriptions/${encodeURIComponent(button.dataset.id)}?patient_id=${encodeURIComponent(state.doctorSelectedPatientId)}`,
            { method: "DELETE" }
          );
          await loadDoctorDashboard();
        } catch (error) {
          window.alert(`Could not delete prescription: ${error.message}`);
        }
      }
    );
  }

  async function loadDoctorPatientChat(fromPoll = false) {
    try {
      const chatData = await api(`/api/doctor-chat?patient_id=${encodeURIComponent(state.doctorChatPatientId)}`);
      const chatBox = el("doctorChatMessages");
      chatBox.innerHTML = (chatData.messages || []).map((m) =>
        `<div class="chat-bubble ${m.sender_role === "doctor" ? "me" : "other"}">
          <div class="chat-meta">
            <strong>${escapeHtml(m.sender_name)} ${m.via_voice ? "🎤" : ""}</strong>
            <button type="button" class="mini-btn speak-msg-btn" data-say="${escapeHtml(encodeURIComponent(m.message_text))}">🔊 Listen</button>
          </div>
          <div>${escapeHtml(m.message_text)}</div>
          <small>${formatLocalTime(m.created_at)}</small>
        </div>`).join("") || "<p>No messages yet with this patient.</p>";
      chatBox.scrollTop = chatBox.scrollHeight;
      chatBox.querySelectorAll(".speak-msg-btn").forEach((b) =>
        b.onclick = () => window.ArogyaVoice.speakText(decodeURIComponent(b.dataset.say), state.lang, true)
      );
    } catch (e) { console.error(e); }
  }

  async function loadDoctorPeerChat(fromPoll = false) {
    try {
      const chatData = await api(`/api/doctor/peer-chat?peer_id=${encodeURIComponent(state.doctorPeerSelectedId)}`);
      const chatBox = el("doctorPeerMessages");
      chatBox.innerHTML = (chatData.messages || []).map((m) =>
        `<div class="chat-bubble ${m.sender_id == state.user.id ? "me" : "other"}">
          <div class="chat-meta">
            <strong>${escapeHtml(m.sender_name)} ${m.via_voice ? "🎤" : ""}</strong>
            <button type="button" class="mini-btn speak-msg-btn" data-say="${escapeHtml(encodeURIComponent(m.message_text))}">🔊 Listen</button>
          </div>
          <div>${escapeHtml(m.message_text)}</div>
          ${m.patient_ref ? `<small>📋 Ref: ${m.patient_ref}</small>` : ""}
          <small>${formatLocalTime(m.created_at)}</small>
        </div>`).join("") || "<p>Start a consultation with this doctor.</p>";
      chatBox.scrollTop = chatBox.scrollHeight;
      chatBox.querySelectorAll(".speak-msg-btn").forEach((b) =>
        b.onclick = () => window.ArogyaVoice.speakText(decodeURIComponent(b.dataset.say), state.lang, true)
      );

      if (fromPoll && chatData.messages && chatData.messages.length > state.lastPeerMsgCount) {
        const latest = chatData.messages[chatData.messages.length - 1];
        if (latest.sender_id != state.user.id)
          window.ArogyaVoice.speakText(`${latest.sender_name} says: ${latest.message_text}`, state.lang, true);
      }
      state.lastPeerMsgCount = chatData.messages ? chatData.messages.length : 0;
    } catch (e) { console.error(e); }
  }

  /* ========== ADMIN TAB SWITCHING ========== */
  function selectAdminTab(tabKey) {
    state.activeAdminTab = tabKey;
    document.querySelectorAll("[data-admintab]").forEach((btn) =>
      btn.classList.toggle("active", btn.getAttribute("data-admintab") === tabKey)
    );
    document.querySelectorAll(".admin-tab-panel").forEach((p) => p.classList.add("hidden"));
    const target = el(`admintab_${tabKey}`);
    if (target) target.classList.remove("hidden");
  }

  /* ========== ADMIN DASHBOARD ========== */
  async function loadAdminDashboard(fromPoll = false) {
    try {
      const data = await api("/api/admin/dashboard");
      const dbStatus = data.db || {};
      const dbMode = dbStatus.backend || "Local SQLite";
      el("adminDbBadge").textContent = `Database Active: ${dbMode}`;
      if (el("supabaseModeText")) el("supabaseModeText").textContent = dbMode;
      if (el("supabaseConnectionError")) {
        el("supabaseConnectionError").textContent = dbStatus.last_error || "";
        el("supabaseConnectionError").classList.toggle("hidden", !dbStatus.last_error);
      }

      renderEmergencyBanner("adminEmergencyBanner", data.alerts, loadAdminDashboard);

      const docs = data.doctors || [];
      const patients = data.patients || [];
      const report = data.report || {};
      const reportMetrics = [
        ["Patients", report.total_patients],
        ["With doctor assigned", report.assigned_patients],
        ["Without doctor", report.unassigned_patients],
        ["Checked in today", report.checked_in_today],
        ["Active doctors", report.active_doctors],
        ["Inactive doctors", report.inactive_doctors],
        ["Recent health readings", report.health_readings],
        ["Pending appointments", report.pending_appointments],
        ["Active emergency alerts", report.active_alerts],
      ];
      el("adminReportCards").innerHTML = reportMetrics.map(([label, value]) =>
        `<div class="report-kpi"><strong>${escapeHtml(value == null ? 0 : value)}</strong><span>${label}</span></div>`
      ).join("");
      el("adminReportPatients").innerHTML = patients.map((patient) => {
        const latestFeeling = patient.feeling_status && patient.feeling_status.latest;
        const latestVitals = patient.latest_metric;
        const doctorNames = (patient.assigned_doctors || []).map((doctor) => escapeHtml(doctor.full_name)).join(", ") || "Unassigned";
        const feeling = latestFeeling
          ? `${escapeHtml(latestFeeling.feeling_label)} • ${formatLocalTime(latestFeeling.created_at)}`
          : "No check-in";
        const vitals = latestVitals
          ? `BP ${escapeHtml(latestVitals.bp_systolic)}/${escapeHtml(latestVitals.bp_diastolic)} • Sugar ${escapeHtml(latestVitals.blood_sugar == null ? "—" : latestVitals.blood_sugar)}`
          : "No vitals";
        return `<tr><td>${escapeHtml(patient.full_name)}</td><td>${doctorNames}</td><td>${feeling}</td><td>${vitals}</td></tr>`;
      }).join("") || `<tr><td colspan="4">No patient records.</td></tr>`;
      el("adminReportDoctors").innerHTML = docs.map((doctor) =>
        `<tr><td>${escapeHtml(doctor.full_name)}</td><td>${doctor.is_active === false || doctor.is_active === 0 ? "Inactive" : "Active"}</td><td>${escapeHtml(doctor.patient_count || 0)}</td></tr>`
      ).join("") || `<tr><td colspan="3">No doctor records.</td></tr>`;

      // Tab: Patients (track + multi-doctor assignment)
      el("adminPatientsTbody").innerHTML = patients.map((p) => {
        const fs = p.feeling_status || {};
        const latest = fs.latest;
        const vitals = p.latest_metric ? `${p.latest_metric.bp_systolic}/${p.latest_metric.bp_diastolic}` : "—";
        const tablets = p.prescriptions && p.prescriptions.length
          ? p.prescriptions.map((rx) => (rx.medicines || []).map((m) => m.name).join(", ")).join(" | ")
          : "None";
        const gender = p.gender ? t(`gender_${p.gender}`) : "—";
        const assignedIds = new Set((p.assigned_doctors || []).map((d) => String(d.id)));
        const docCheckboxes = docs.map((d) =>
          `<label style="display:flex;align-items:center;gap:4px;font-size:0.82em;">
            <input type="checkbox" class="multi-doc-cb" data-patient="${p.id}" data-doc="${d.id}"
              ${assignedIds.has(String(d.id)) ? "checked" : ""}> ${d.full_name}
          </label>`).join("");
        return `<tr>
          <td><strong>${p.full_name}</strong><br><small>Age ${p.age} • ${t("gender_label")}: ${escapeHtml(gender)} • ${p.phone || "—"}<br>${p.medical_conditions || "—"}</small></td>
          <td>
            <div class="row-wrap" style="gap:4px;">${docCheckboxes}</div>
            <button type="button" class="mini-btn save-assign-btn" data-patient="${p.id}" style="margin-top:4px;">💾 Save Assignment</button>
          </td>
          <td>${latest ? `<span class="badge badge-${latest.feeling_code}">${latest.feeling_label}</span><br><small>${latest.note || ""}</small>` : "Pending"}</td>
          <td>${fs.is_locked ? `<span class="badge badge-lock">🔒 ${fs.remaining_human}</span>` : "Unlocked"}</td>
          <td>BP ${vitals}<br><small style="font-size:0.75em;">💊 ${tablets.substring(0, 60)}${tablets.length > 60 ? "…" : ""}</small></td>
        </tr>`;
      }).join("");

      el("adminPatientsTbody").querySelectorAll(".save-assign-btn").forEach((btn) => {
        btn.onclick = async () => {
          const pid = btn.dataset.patient;
          const checked = [...document.querySelectorAll(`.multi-doc-cb[data-patient="${pid}"]:checked`)];
          const docIds = checked.map((cb) => cb.dataset.doc);
          await api("/api/admin/assign-doctor", {
            method: "POST",
            body: JSON.stringify({ patient_id: pid, doctor_ids: docIds }),
          });
          window.ArogyaVoice.speakText("Doctor assignment saved.", state.lang, true);
          loadAdminDashboard();
        };
      });

      // Tab: Doctors list
      el("adminDoctorsList").innerHTML = docs.map((d) =>
        `<div class="info-card" style="${d.is_active === false ? 'opacity:0.6;' : ''}">
          <div class="modal-header">
            <div>
              <strong>🩺 ${d.full_name}</strong>
              <span class="badge ${d.is_active === false ? 'badge-lock' : 'badge-good'}" style="margin-left:8px;">${d.is_active === false ? 'Inactive' : 'Active'}</span>
            </div>
            <button type="button" class="mini-btn toggle-doc-btn" data-id="${d.id}" data-active="${d.is_active !== false ? '1' : '0'}">
              ${d.is_active === false ? '✅ Activate' : '⛔ Deactivate'}
            </button>
          </div>
          <small>${d.medical_conditions || "Specialist"} | 📞 ${d.phone || "—"}</small>
        </div>`).join("") || "<p>No doctors registered.</p>";

      el("adminDoctorsList").querySelectorAll(".toggle-doc-btn").forEach((btn) =>
        btn.onclick = async () => {
          await api("/api/admin/toggle-doctor", {
            method: "POST",
            body: JSON.stringify({ doctor_id: btn.dataset.id, is_active: btn.dataset.active !== "1" }),
          });
          loadAdminDashboard();
        }
      );

      // Populate create-patient doctor checkboxes
      const cbWrap = el("newPatDoctorsCheckboxes");
      if (cbWrap) {
        cbWrap.innerHTML = docs.map((d) =>
          `<label style="display:flex;align-items:center;gap:4px;font-size:0.85em;">
            <input type="checkbox" class="new-pat-doc-cb" value="${d.id}"> ${d.full_name}
          </label>`).join("");
      }

      // Admin food list
      const adminFoodList = el("adminFoodList");
      if (adminFoodList) {
        adminFoodList.innerHTML = (data.food_facilities || []).map((f) => {
          const mapsUrl = foodMapsUrl(f);
          return `<div class="item-row">
            <strong>🍲 ${escapeHtml(f.name)} — ${escapeHtml(f.city)}</strong>
            <small>${escapeHtml(f.hospital_nearby)} | ${escapeHtml(f.meal_cost)} | ${escapeHtml(f.timings)}</small>
            <div class="row-wrap">
              <a href="${escapeHtml(mapsUrl)}" target="_blank" rel="noopener noreferrer" class="gmaps-btn">📍 Google Maps</a>
              <button type="button" class="mini-btn edit-food-btn" data-id="${escapeHtml(f.id)}">Edit</button>
              <button type="button" class="mini-btn delete-food-btn" data-id="${escapeHtml(f.id)}">Delete</button>
            </div>
          </div>`;
        }).join("") || "<p>No food counters added yet.</p>";
        adminFoodList.querySelectorAll(".edit-food-btn").forEach((button) => {
          button.onclick = () => {
            const facility = (data.food_facilities || []).find((item) => String(item.id) === button.dataset.id);
            if (!facility) return;
            state.editingFoodId = facility.id;
            el("foodName").value = facility.name || "";
            el("foodHospital").value = facility.hospital_nearby || "";
            el("foodAddress").value = facility.address || "";
            el("foodMapsLink").value = normalizeGoogleMapsLink(facility.maps_query);
            el("foodCity").value = facility.city || "";
            el("foodDist").value = facility.distance_km || "";
            el("foodTimings").value = facility.timings || "";
            el("foodCost").value = facility.meal_cost || "";
            el("foodDetails").value = facility.meal_details || "";
            el("foodPhone").value = facility.contact_phone || "";
            el("addFoodMsg").textContent = `Editing ${facility.name}`;
            el("adminAddFoodForm").querySelector('[type="submit"]').textContent = "Update Food Counter";
            showEl("foodCancelEditBtn");
            selectAdminTab("food");
            el("foodName").focus();
          };
        });
        adminFoodList.querySelectorAll(".delete-food-btn").forEach((button) => {
          button.onclick = async () => {
            if (!window.confirm("Delete this food counter?")) return;
            await api(`/api/admin/food/${encodeURIComponent(button.dataset.id)}`, { method: "DELETE" });
            await loadAdminDashboard();
          };
        });
      }

      // Alert log
      el("adminAlertsList").innerHTML = (data.alerts || []).length
        ? data.alerts.map((a) =>
            `<div class="item-row">
              <strong>🚨 ${a.patient_name} → Doctors & Admin (Called ${a.emergency_number})</strong>
              <small>Status: <strong>${a.status}</strong> ${a.acknowledged_by ? "by " + a.acknowledged_by : ""} • ${formatLocalTime(a.created_at)}</small>
            </div>`).join("")
        : "<p>No emergency alerts recorded.</p>";

    } catch (e) { console.error(e); }
  }

  /* ========== BIND EVENTS ========== */
  function bindEvents() {
    window.addEventListener("popstate", () => {
      if (state.user) return;
      const match = window.location.pathname.match(/^\/login\/(patient|doctor|admin)$/);
      if (match) showAuthView("login", match[1]);
      else if (window.location.pathname === "/login") showAuthView("login", "");
      else {
        showHomeView();
        speakHomeWelcome();
      }
    });

    // Top bar: Home, Login nav
    el("navHomeBtn").onclick = showHomeRoute;
    el("navLoginBtn").onclick = showGenericLogin;
    el("brandHomeTrigger").onclick = () => state.user ? null : showHomeRoute();
    el("brandHomeTrigger").onkeydown = (e) => { if (e.key === "Enter") el("brandHomeTrigger").click(); };

    // Home page buttons
    el("homeLoginBtn").onclick = showGenericLogin;
    el("homeRegisterBtn").onclick = () => showRoleLogin("patient", "register");
    el("homeListenBtn").onclick = () => window.ArogyaVoice.speakText(t("welcome_speech"), state.lang);

    // Auth page
    el("backToHomeBtn").onclick = showHomeRoute;
    el("speakWelcomeBtn").onclick = () => window.ArogyaVoice.speakText(t("welcome_speech"), state.lang, true);
    el("loginRoleSelect").onchange = (event) => {
      const role = event.target.value;
      state.expectedRole = role;
      window.history.replaceState({}, "", role ? `/login/${role}` : "/login");
      showAuthView("login", role);
    };
    el("tabLoginBtn").onclick = () => { showEl("loginForm"); hideEl("registerForm"); el("tabLoginBtn").classList.add("active"); el("tabRegisterBtn").classList.remove("active"); };
    el("tabRegisterBtn").onclick = () => { showEl("registerForm"); hideEl("loginForm"); el("tabRegisterBtn").classList.add("active"); el("tabLoginBtn").classList.remove("active"); };

    // Login form
    el("loginForm").onsubmit = async (e) => {
      e.preventDefault();
      const errBox = el("loginError");
      errBox.classList.add("hidden");
      try {
        const res = await api("/api/login", {
          method: "POST",
          body: JSON.stringify({
            username: el("loginUsername").value,
            password: el("loginPassword").value,
            expected_role: state.expectedRole,
          }),
        });
        showPortalForUser(res.user, true);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.classList.remove("hidden");
      }
    };

    // Demo chips
    document.querySelectorAll(".demo-chip").forEach((btn) =>
      btn.onclick = async () => {
        if (state.dbBackend === "Supabase") {
          el("loginError").textContent = t("demo_accounts_local_only");
          el("loginError").classList.remove("hidden");
          return;
        }
        try {
          const res = await api("/api/login", {
            method: "POST",
            body: JSON.stringify({
              username: btn.dataset.user,
              password: btn.dataset.pass,
              expected_role: state.expectedRole,
            }),
          });
          showPortalForUser(res.user, true);
        } catch (err) {
          el("loginError").textContent = err.message;
          el("loginError").classList.remove("hidden");
        }
      }
    );

    // Register form
    el("registerForm").onsubmit = async (e) => {
      e.preventDefault();
      const errBox = el("registerError");
      errBox.classList.add("hidden");
      try {
        const res = await api("/api/register", {
          method: "POST",
          body: JSON.stringify({
            full_name: el("regFullName").value,
            username: el("regUsername").value,
            password: el("regPassword").value,
            age: el("regAge").value,
            gender: el("regGender").value,
            phone: el("regPhone").value,
            conditions: el("regConditions").value,
            language: state.lang,
          }),
        });
        showPortalForUser(res.user, true);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.classList.remove("hidden");
      }
    };

    // Logout
    el("logoutBtn").onclick = async () => {
      await api("/api/logout", { method: "POST" }).catch(() => {});
      logoutUI();
    };

    // Language & Font
    el("langSelect").onchange = async (e) => {
      applyLanguage(e.target.value);
      if (state.user) {
        await api("/api/preferences", { method: "POST", body: JSON.stringify({ language: state.lang }) }).catch(() => {});
        if (state.user.role === "patient") speakModuleGuide(state.activeModule, true);
      }
    };
    document.querySelectorAll("[data-font]").forEach((btn) =>
      btn.onclick = async () => {
        applyFontScale(btn.getAttribute("data-font"));
        if (state.user) await api("/api/preferences", { method: "POST", body: JSON.stringify({ font_scale: state.font }) }).catch(() => {});
      }
    );

    // Voice Guide toggle
    el("voiceGuideToggle").onclick = () => {
      window.ArogyaVoice.setEnabled(!window.ArogyaVoice.isEnabled());
      updateVoiceToggleLabel();
    };

    // Speech widget (shrink/expand)
    wireSpeechWidget();

    // Emergency
    el("emergencyBtn").onclick = triggerEmergencySOS;
    el("closeEmergencyModalBtn").onclick = () => el("emergencyModal").classList.add("hidden");

    // Module navigation
    document.querySelectorAll(".module-card, .mob-nav-btn").forEach((btn) =>
      btn.onclick = () => selectPatientModule(btn.getAttribute("data-module"), true)
    );
    document.querySelectorAll("[data-speak-module]").forEach((btn) =>
      btn.onclick = () => speakModuleGuide(btn.getAttribute("data-speak-module"), true)
    );

    // Doctor subtabs
    document.querySelectorAll("[data-doctab]").forEach((btn) =>
      btn.onclick = () => {
        const tab = btn.getAttribute("data-doctab");
        selectDocTab(tab);
        if (tab === "ai_assistant") loadChatbotMessages("doctorBotMessages", "doctorBotError");
        if (state.user && state.user.role === "doctor") loadDoctorDashboard();
      }
    );

    // Admin subtabs
    document.querySelectorAll("[data-admintab]").forEach((btn) =>
      btn.onclick = () => {
        const tab = btn.getAttribute("data-admintab");
        selectAdminTab(tab);
        if (tab === "assistant") loadChatbotMessages("adminBotMessages", "adminBotError");
        if (state.user && state.user.role === "admin") loadAdminDashboard();
      }
    );

    // Feeling modal
    el("openFeelingBtn").onclick = async () => { const fs = await api("/api/feeling"); openFeelingModal(fs); };
    el("speakFeelingModalBtn").onclick = () => speakModuleGuide("feeling_modal", true);
    document.querySelectorAll(".feeling-choice").forEach((btn) =>
      btn.onclick = () => {
        document.querySelectorAll(".feeling-choice").forEach((b) => b.classList.remove("selected"));
        btn.classList.add("selected");
        state.selectedFeeling = { code: btn.dataset.code, label: btn.dataset.label };
      }
    );
    el("feelingMicBtn").onclick = () =>
      window.ArogyaVoice.startSpeechToText(el("feelingMicBtn"), el("feelingNoteInput"), state.lang);
    el("submitFeelingBtn").onclick = async () => {
      const errBox = el("feelingError");
      errBox.classList.add("hidden");
      try {
        const res = await api("/api/feeling", {
          method: "POST",
          body: JSON.stringify({
            feeling_code: state.selectedFeeling.code,
            feeling_label: state.selectedFeeling.label,
            note: el("feelingNoteInput").value,
          }),
        });
        renderFeelingBadge(res.status);
        openFeelingModal(res.status);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.classList.remove("hidden");
      }
    };
    el("closeFeelingModalBtn").onclick = () => el("feelingModal").classList.add("hidden");

    // Appointment form (patient request)
    el("appointmentForm").onsubmit = async (e) => {
      e.preventDefault();
      const docId = el("apptDoctorSelect") ? el("apptDoctorSelect").value : null;
      await api("/api/appointments", {
        method: "POST",
        body: JSON.stringify({
          scheduled_for: el("apptTime").value,
          reason: el("apptReason").value,
          doctor_id: docId,
        }),
      });
      el("apptTime").value = "";
      el("apptReason").value = "";
      window.ArogyaVoice.speakText("Your appointment request has been sent to your doctor.", state.lang, true);
      loadHealthModule();
    };

    // Role-specific chat interfaces use the same authenticated assistant endpoint.
    bindChatbot("chatbotForm", "botMicBtn", "chatbotInput", "chatbotMessages", "botAutoSpeak", "chatbotError");
    bindChatbot("doctorBotForm", "doctorBotMicBtn", "doctorBotInput", "doctorBotMessages", "doctorBotAutoSpeak", "doctorBotError");
    bindChatbot("adminBotForm", "adminBotMicBtn", "adminBotInput", "adminBotMessages", "adminBotAutoSpeak", "adminBotError");
    document.querySelectorAll(".bot-quick").forEach((button) =>
      button.onclick = () => sendChatbotQuestion(
        button.dataset.q,
        "chatbotMessages",
        "botAutoSpeak",
        "chatbotError"
      )
    );

    // Talk to Doctor (patient) — multi-doctor select
    el("patientTalkDoctorSelect").onchange = (e) => {
      state.patientTalkDoctorId = e.target.value;
      loadPatientDoctorChat();
    };
    el("docChatMicBtn").onclick = () =>
      window.ArogyaVoice.startSpeechToText(el("docChatMicBtn"), el("patientDoctorInput"), state.lang, async (spoken) => {
        el("patientDoctorInput").value = "";
        await api("/api/doctor-chat", {
          method: "POST",
          body: JSON.stringify({ message_text: spoken, via_voice: true, doctor_id: state.patientTalkDoctorId }),
        });
        loadPatientDoctorChat();
      });
    el("patientDoctorForm").onsubmit = async (e) => {
      e.preventDefault();
      const inp = el("patientDoctorInput");
      const text = inp.value.trim();
      if (!text) return;
      inp.value = "";
      await api("/api/doctor-chat", {
        method: "POST",
        body: JSON.stringify({ message_text: text, via_voice: false, doctor_id: state.patientTalkDoctorId }),
      });
      loadPatientDoctorChat();
    };

    // OCR
    el("ocrFile").onchange = async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      showEl("ocrPreviewWrap");
      el("ocrPreviewImg").src = URL.createObjectURL(file);
      const extracted = await runClientTesseract(file, state.lang);
      if (extracted) el("ocrText").value = extracted;
    };
    document.querySelectorAll(".sample-ocr-btn").forEach((btn) =>
      btn.onclick = async () => {
        const sample = btn.dataset.sample;
        const url = `/static/samples/${sample}`;
        showEl("ocrPreviewWrap");
        el("ocrPreviewImg").src = url;
        el("ocrTitle").value = sample.includes("amlodipine") ? "Amlodipine BP Strip" : "Diabetes & BP Prescription";
        const extracted = await runClientTesseract(url, state.lang);
        el("ocrText").value = extracted ||
          (sample.includes("amlodipine")
            ? "Tab Amlodipine 5mg - 1-0-0 (After Breakfast)\nTab Dolo 650 (Paracetamol) - If Fever"
            : "Tab Amlodipine 5mg - 1-0-0 (After Breakfast)\nTab Metformin 500mg - 1-0-1 (After Food)\nTab Atorvastatin 10mg - 0-0-1 (At Bedtime)");
      }
    );
    el("ocrForm").onsubmit = async (e) => {
      e.preventDefault();
      window.ArogyaVoice.prepareAudioPlayback();
      const result = el("ocrResult");
      const resultText = el("ocrResultText");
      const resultSource = el("ocrResultSource");
      result.classList.remove("hidden");
      resultText.textContent = "Analyzing the report…";
      resultSource.textContent = "";
      const fd = new FormData();
      fd.append("title", el("ocrTitle").value || "Scanned Prescription");
      fd.append("ocr_text", el("ocrText").value);
      fd.append("language", state.lang);
      const file = el("ocrFile").files[0];
      if (file) fd.append("file", file);
      try {
        const res = await api("/api/prescriptions/analyze", { method: "POST", body: fd });
        await loadPrescriptions();
        const summary = res.prescription && res.prescription.simplified_summary;
        resultText.textContent = summary || "The report could not be interpreted.";
        resultSource.textContent = res.ai_advice_used
          ? "AI-assisted report explanation and medication purpose. Confirm medication use and treatment with your doctor."
          : res.ai_medicine_purposes_used
            ? "Gemini explained common medication uses; your doctor can confirm why each was prescribed for you."
          : "AI service unavailable; showing the basic text extraction summary. Configure a Gemini API key for AI interpretation.";
        if (summary) window.ArogyaVoice.speakText(summary, state.lang);
      } catch (err) {
        resultText.textContent = err.message;
        resultSource.textContent = "The report could not be analyzed.";
      }
    };

    // Food filters
    el("foodSearchInput").oninput = loadFoodFacilities;
    el("foodCitySelect").onchange = loadFoodFacilities;

    // ---- Doctor Portal event bindings ----
    // Clinical patient select
    el("doctorClinicalPatientSelect").onchange = (e) => {
      state.doctorSelectedPatientId = e.target.value;
      loadDoctorDashboard();
    };

    // Doctor update patient BP
    el("docUpdateBpForm").onsubmit = async (e) => {
      e.preventDefault();
      if (!state.doctorSelectedPatientId) return;
      await api("/api/health", {
        method: "POST",
        body: JSON.stringify({
          patient_id: state.doctorSelectedPatientId,
          bp_systolic: el("docBpSys").value,
          bp_diastolic: el("docBpDia").value,
          blood_sugar: el("docSugar").value,
          heart_rate: el("docHr").value,
          notes: el("docBpNote").value || "Recorded by doctor",
        }),
      });
      window.ArogyaVoice.speakText("Patient vitals updated.", state.lang, true);
      loadDoctorDashboard();
    };

    // Doctor prescribe
    el("docPrescribeForm").onsubmit = async (e) => {
      e.preventDefault();
      if (!state.doctorSelectedPatientId) return;
      await api("/api/doctor/prescribe", {
        method: "POST",
        body: JSON.stringify({
          patient_id: state.doctorSelectedPatientId,
          title: el("docRxTitle").value,
          ocr_text: el("docRxText").value,
          language: state.lang,
        }),
      });
      el("docRxTitle").value = "";
      el("docRxText").value = "";
      window.ArogyaVoice.speakText("Prescription saved for patient.", state.lang, true);
      loadDoctorDashboard();
    };

    // Doctor book appointment
    el("docBookApptForm").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/appointments", {
        method: "POST",
        body: JSON.stringify({
          patient_id: el("docBookApptPatient").value,
          scheduled_for: el("docBookApptTime").value,
          reason: el("docBookApptReason").value,
          doctor_note: el("docBookApptNote").value,
          created_by_role: "doctor",
          status: "Confirmed",
        }),
      });
      el("docBookApptTime").value = "";
      el("docBookApptReason").value = "";
      el("docBookApptNote").value = "";
      window.ArogyaVoice.speakText("Appointment booked for patient.", state.lang, true);
      loadDoctorDashboard();
    };

    // Doctor chat patient select
    el("doctorChatPatientSelect").onchange = (e) => {
      state.doctorChatPatientId = e.target.value;
      loadDoctorPatientChat();
    };
    el("doctorReplyMicBtn").onclick = () =>
      window.ArogyaVoice.startSpeechToText(el("doctorReplyMicBtn"), el("doctorReplyInput"), state.lang, async (spoken) => {
        el("doctorReplyInput").value = "";
        await api("/api/doctor-chat", {
          method: "POST",
          body: JSON.stringify({ patient_id: state.doctorChatPatientId, message_text: spoken, via_voice: true }),
        });
        loadDoctorPatientChat();
      });
    el("doctorReplyForm").onsubmit = async (e) => {
      e.preventDefault();
      const inp = el("doctorReplyInput");
      const text = inp.value.trim();
      if (!text) return;
      inp.value = "";
      await api("/api/doctor-chat", {
        method: "POST",
        body: JSON.stringify({ patient_id: state.doctorChatPatientId, message_text: text, via_voice: false }),
      });
      loadDoctorPatientChat();
    };

    // Doctor peer chat
    el("doctorPeerSelect").onchange = (e) => {
      state.doctorPeerSelectedId = e.target.value;
      state.lastPeerMsgCount = 0;
      loadDoctorPeerChat();
    };
    el("doctorPeerMicBtn").onclick = () =>
      window.ArogyaVoice.startSpeechToText(el("doctorPeerMicBtn"), el("doctorPeerInput"), state.lang, async (spoken) => {
        el("doctorPeerInput").value = "";
        await api("/api/doctor/peer-chat", {
          method: "POST",
          body: JSON.stringify({
            peer_id: state.doctorPeerSelectedId,
            message_text: spoken,
            via_voice: true,
            patient_ref: el("peerPatientRef") ? el("peerPatientRef").value : "",
          }),
        });
        loadDoctorPeerChat();
      });
    el("doctorPeerForm").onsubmit = async (e) => {
      e.preventDefault();
      const inp = el("doctorPeerInput");
      const text = inp.value.trim();
      if (!text) return;
      inp.value = "";
      await api("/api/doctor/peer-chat", {
        method: "POST",
        body: JSON.stringify({
          peer_id: state.doctorPeerSelectedId,
          message_text: text,
          via_voice: false,
          patient_ref: el("peerPatientRef") ? el("peerPatientRef").value : "",
        }),
      });
      loadDoctorPeerChat();
    };

    // ---- Admin Portal event bindings ----
    el("adminCreateDoctorForm").onsubmit = async (e) => {
      e.preventDefault();
      const msgEl = el("createDocMsg");
      try {
        await api("/api/admin/create-doctor", {
          method: "POST",
          body: JSON.stringify({
            full_name: el("newDocName").value,
            username: el("newDocUser").value,
            password: el("newDocPass").value,
            phone: el("newDocPhone").value,
            specialization: el("newDocSpec").value,
          }),
        });
        msgEl.textContent = "✅ Doctor account created successfully!";
        msgEl.style.color = "green";
        el("adminCreateDoctorForm").reset();
        loadAdminDashboard();
      } catch (err) {
        msgEl.textContent = `❌ ${err.message}`;
        msgEl.style.color = "red";
      }
    };

    el("adminCreatePatientForm").onsubmit = async (e) => {
      e.preventDefault();
      const msgEl = el("createPatMsg");
      const selectedDocs = [...document.querySelectorAll(".new-pat-doc-cb:checked")].map((cb) => cb.value);
      try {
        await api("/api/admin/create-patient", {
          method: "POST",
          body: JSON.stringify({
            full_name: el("newPatName").value,
            username: el("newPatUser").value,
            password: el("newPatPass").value,
            age: el("newPatAge").value,
            gender: el("newPatGender").value,
            phone: el("newPatPhone").value,
            conditions: el("newPatCond").value,
            doctor_ids: selectedDocs,
          }),
        });
        msgEl.textContent = "✅ Patient account created successfully!";
        msgEl.style.color = "green";
        el("adminCreatePatientForm").reset();
        loadAdminDashboard();
      } catch (err) {
        msgEl.textContent = `❌ ${err.message}`;
        msgEl.style.color = "red";
      }
    };

    el("adminAddFoodForm").onsubmit = async (e) => {
      e.preventDefault();
      const msgEl = el("addFoodMsg");
      try {
        const name = el("foodName").value;
        const address = el("foodAddress").value;
        const city = el("foodCity").value;
        const facility = {
          name: name,
          hospital_nearby: el("foodHospital").value,
          address: address,
          city: city,
          distance_km: el("foodDist").value,
          timings: el("foodTimings").value,
          meal_cost: el("foodCost").value,
          meal_details: el("foodDetails").value,
          contact_phone: el("foodPhone").value,
          maps_query: el("foodMapsLink").value.trim(),
        };
        const editingId = state.editingFoodId;
        await api(editingId ? `/api/admin/food/${encodeURIComponent(editingId)}` : "/api/admin/food", {
          method: editingId ? "PUT" : "POST",
          body: JSON.stringify(facility),
        });
        msgEl.textContent = editingId ? "✅ Food counter updated." : "✅ Food counter added successfully!";
        msgEl.style.color = "green";
        el("adminAddFoodForm").reset();
        state.editingFoodId = null;
        el("adminAddFoodForm").querySelector('[type="submit"]').textContent = "Add Food Counter";
        hideEl("foodCancelEditBtn");
        loadAdminDashboard();
      } catch (err) {
        msgEl.textContent = `❌ ${err.message}`;
        msgEl.style.color = "red";
      }
    };

    el("foodCancelEditBtn").onclick = () => {
      state.editingFoodId = null;
      el("adminAddFoodForm").reset();
      el("adminAddFoodForm").querySelector('[type="submit"]').textContent = "Add Food Counter";
      el("addFoodMsg").textContent = "";
      hideEl("foodCancelEditBtn");
    };

    el("supabaseConfigForm").onsubmit = async (e) => {
      e.preventDefault();
      const msgEl = el("sbStatusMsg");
      try {
        const res = await api("/api/admin/supabase-config", {
          method: "POST",
          body: JSON.stringify({ url: el("sbUrlInput").value, key: el("sbKeyInput").value }),
        });
        msgEl.textContent = res.message;
        if (res.db && res.db.backend) {
          state.dbBackend = res.db.backend;
          updateDemoLoginNotice();
        }
        loadAdminDashboard();
      } catch (err) {
        msgEl.textContent = err.message;
      }
    };
    el("useSqliteBtn").onclick = async () => {
      const msgEl = el("sbStatusMsg");
      try {
        const res = await api("/api/admin/supabase-config", {
          method: "POST",
          body: JSON.stringify({ url: "", key: "" }),
        });
        msgEl.textContent = res.message;
        window.location.reload();
      } catch (err) {
        msgEl.textContent = err.message;
      }
    };
  }

  /* ========== INIT ========== */
  async function init() {
    applyLanguage(state.lang);
    applyFontScale(state.font);
    bindEvents();

    // Both the unified and role-specific login URLs should open sign-in.
    if (state.expectedRole || window.location.pathname === "/login") {
      showAuthView("login", state.expectedRole);
    } else {
      showHomeView();
    }

    try {
      const status = await api("/api/status");
      state.dbBackend = (status.db && status.db.backend) || "Local SQLite";
      updateDemoLoginNotice();
      if (status.user) {
        showPortalForUser(status.user, false);
      }
    } catch (e) {
      console.error("Status check failed:", e);
    }
    if (!state.user && window.location.pathname === "/" && window.ArogyaVoice.isEnabled()) {
      window.setTimeout(speakHomeWelcome, 300);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();

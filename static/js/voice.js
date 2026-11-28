(function () {
  const LANG_TO_LOCALE = {
    en: "en-IN",
    hi: "hi-IN",
    kn: "kn-IN",
  };

  let voiceEnabled = localStorage.getItem("arogya_voice_enabled") !== "0";
  let lastSpokenText = "";
  let lastSpokenLang = "en";
  let activeRecognition = null;
  let activeAudio = null;
  let activeAudioContext = null;
  let activeAudioContextReady = null;
  let activeAudioSource = null;
  let speechRequestId = 0;
  let isShrunk = false;

  function pickVoice(locale) {
    if (!("speechSynthesis" in window)) return null;
    const voices = window.speechSynthesis.getVoices() || [];
    if (!voices.length) return null;
    const short = locale.split("-")[0];
    return (
      voices.find((v) => v.lang.toLowerCase() === locale.toLowerCase()) ||
      voices.find((v) => v.lang.toLowerCase().startsWith(short)) ||
      null
    );
  }

  function getLocale(lang) {
    return LANG_TO_LOCALE[lang] || (lang.includes("-") ? lang : `${lang}-${lang.toUpperCase()}`);
  }

  function applyShrinkState() {
    const expanded = document.getElementById("speechExpandedBox");
    const compact = document.getElementById("speechCompactIcon");
    if (!expanded || !compact) return;
    if (isShrunk) {
      expanded.classList.add("hidden");
      compact.classList.remove("hidden");
    } else {
      compact.classList.add("hidden");
      expanded.classList.remove("hidden");
    }
  }

  function showBanner(text) {
    const widget = document.getElementById("speechBanner");
    const msg = document.getElementById("speechBannerMsg");
    if (widget && msg) {
      msg.textContent = text;
      widget.classList.remove("hidden");
      applyShrinkState();
    }
  }

  function toSpeechText(text) {
    return String(text)
      .replace(/(\d)\s*\*\s*(\d)/g, "$1 times $2")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
      .replace(/^\s*[-+]\s+/gm, "")
      .replace(/[*_`#]/g, "")
      .replace(/[ \t]{2,}/g, " ")
      .trim();
  }

  function setShrunk(val) {
    isShrunk = !!val;
    applyShrinkState();
  }

  function resumeAudioContext(context) {
    if (context.state === "running") return Promise.resolve(true);
    if (activeAudioContext === context && activeAudioContextReady) return activeAudioContextReady;
    let resume;
    try {
      resume = context.resume();
    } catch (error) {
      console.warn("Could not resume Web Audio playback:", error);
      return Promise.resolve(false);
    }
    const ready = resume.then(
      () => {
        const isRunning = context.state === "running";
        if (!isRunning && activeAudioContext === context) activeAudioContextReady = null;
        return isRunning;
      },
      () => {
        if (activeAudioContext === context) activeAudioContextReady = null;
        return false;
      }
    );
    if (activeAudioContext === context) activeAudioContextReady = ready;
    return ready;
  }

  function prepareAudioPlayback() {
    if (!voiceEnabled) return false;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return false;
    try {
      if (!activeAudioContext || activeAudioContext.state === "closed") {
        activeAudioContext = new AudioContextClass();
        activeAudioContextReady = null;
      }
      return resumeAudioContext(activeAudioContext);
    } catch (error) {
      console.warn("Could not prepare audio playback:", error);
      return false;
    }
  }

  function stopSpeaking(preserveAudioContext = false) {
    speechRequestId += 1;
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    if (activeAudio) {
      activeAudio.pause();
      activeAudio.src = "";
      activeAudio = null;
    }
    if (activeAudioSource) {
      try {
        activeAudioSource.stop();
      } catch (_) {}
      activeAudioSource = null;
    }
    if (activeAudioContext && !preserveAudioContext) {
      const context = activeAudioContext;
      activeAudioContext = null;
      activeAudioContextReady = null;
      context.close().catch(() => {});
    }
  }

  function speakWithBrowser(text, locale, voice, requestId, fallbackReason = "") {
    if (!("speechSynthesis" in window)) return false;
    try {
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = locale;
      if (voice) utter.voice = voice;
      utter.rate = 0.92;
      utter.pitch = 1.0;
      utter.onerror = (event) => {
        if (requestId === speechRequestId && voiceEnabled) {
          console.warn("Browser speech playback failed:", event.error);
          const language = {
            en: "English",
            hi: "Hindi",
            kn: "Kannada",
          }[locale.split("-")[0]] || "selected language";
          const geminiError = fallbackReason ? ` Gemini TTS failed: ${fallbackReason}.` : "";
          showBanner(`${language} voice is unavailable. Install a ${language} speech voice on this device or configure Gemini TTS.${geminiError}`);
        }
      };
      window.speechSynthesis.speak(utter);
      return true;
    } catch (error) {
      console.warn("SpeechSynthesis error:", error);
      return false;
    }
  }

  async function speakWithGemini(text, lang, requestId, audioContext, contextReady, fallback) {
    try {
      const response = await fetch("/api/speech", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, language: lang }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Speech service request failed.");
      if (requestId !== speechRequestId || !voiceEnabled) return;

      if (audioContext && contextReady && await contextReady) {
        try {
          const binary = window.atob(data.audio);
          const bytes = new Uint8Array(binary.length);
          for (let index = 0; index < binary.length; index++) {
            bytes[index] = binary.charCodeAt(index);
          }
          const audioBuffer = await audioContext.decodeAudioData(bytes.buffer);
          if (requestId !== speechRequestId || !voiceEnabled || activeAudioContext !== audioContext) return;
          const source = audioContext.createBufferSource();
          source.buffer = audioBuffer;
          source.connect(audioContext.destination);
          source.onended = () => {
            if (activeAudioSource === source) activeAudioSource = null;
            if (activeAudioContext === audioContext) {
              activeAudioContext = null;
              activeAudioContextReady = null;
              audioContext.close().catch(() => {});
            }
          };
          activeAudioSource = source;
          source.start();
          return;
        } catch (error) {
          console.warn("Web Audio playback failed; trying browser audio playback:", error);
        }
      }
      if (audioContext && activeAudioContext === audioContext) {
        activeAudioContext = null;
        activeAudioContextReady = null;
        audioContext.close().catch(() => {});
      }

      const audio = new Audio(`data:${data.mime_type || "audio/wav"};base64,${data.audio}`);
      activeAudio = audio;
      audio.onended = () => {
        if (activeAudio === audio) activeAudio = null;
      };
      await audio.play();
    } catch (error) {
      if (requestId === speechRequestId && voiceEnabled) {
        if (audioContext && activeAudioContext === audioContext) {
          activeAudioContext = null;
          activeAudioContextReady = null;
          audioContext.close().catch(() => {});
        }
        if (fallback && fallback(error.message)) return;
        const language = { en: "English", hi: "Hindi", kn: "Kannada" }[lang] || "English";
        showBanner(
          `${text}\n\n${language} voice playback failed. ${error.message} Install the ${language} speech voice on this device or check Gemini TTS access.`
        );
        console.warn("Gemini speech fallback failed:", error);
      }
    }
  }

  function speakText(text, lang = "en") {
    if (!text) return;
    text = toSpeechText(text);
    if (!text) return;
    lastSpokenText = text;
    lastSpokenLang = lang;
    showBanner(text);
    if (!voiceEnabled) return;
    stopSpeaking(true);
    const requestId = speechRequestId;
    const locale = getLocale(lang);
    const voice = pickVoice(locale);
    const languageCode = lang.split("-")[0].toLowerCase();
    if (["en", "hi", "kn"].includes(languageCode) && (languageCode !== "en" || !voice)) {
      let audioContext = activeAudioContext;
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      if ((!audioContext || audioContext.state === "closed") && AudioContextClass) {
        try {
          audioContext = new AudioContextClass();
          activeAudioContext = audioContext;
          activeAudioContextReady = null;
        } catch (error) {
          console.warn("Could not initialize Web Audio playback:", error);
        }
      }
      const contextReady = audioContext ? resumeAudioContext(audioContext) : null;
      const browserFallback = languageCode !== "en"
        ? (errorMessage) => speakWithBrowser(text, locale, voice, requestId, errorMessage)
        : null;
      speakWithGemini(text, languageCode, requestId, audioContext, contextReady, browserFallback);
      return;
    }
    speakWithBrowser(text, locale, voice, requestId);
  }

  function playEmergencyTone() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      [0, 0.25, 0.5].forEach((offset) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(880, ctx.currentTime + offset);
        gain.gain.setValueAtTime(0.18, ctx.currentTime + offset);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + offset + 0.2);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + offset);
        osc.stop(ctx.currentTime + offset + 0.21);
      });
    } catch (_) {}
  }

  function startSpeechToText(btnEl, inputEl, lang = "en", onFinalText = null) {
    const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Rec) {
      alert("Voice typing in English, Hindi, or Kannada requires Chrome or Microsoft Edge. You can still type your message!");
      return;
    }

    if (activeRecognition) {
      try {
        activeRecognition.stop();
      } catch (_) {}
      activeRecognition = null;
      btnEl.classList.remove("listening");
      return;
    }

    const rec = new Rec();
    rec.lang = getLocale(lang);
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    activeRecognition = rec;
    btnEl.classList.add("listening");

    let finalTranscript = "";
    rec.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const tr = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalTranscript += tr + " ";
        else interim += tr;
      }
      if (inputEl) {
        inputEl.value = (finalTranscript + interim).trim();
      }
    };

    rec.onerror = (event) => {
      btnEl.classList.remove("listening");
      activeRecognition = null;
      const error = event && event.error;
      if (error === "aborted") return;
      const language = { en: "English", hi: "Hindi", kn: "Kannada" }[lang] || "selected language";
      const message = {
        "not-allowed": "Allow microphone access in your browser, then try voice typing again.",
        "service-not-allowed": "Allow speech recognition in your browser, then try again.",
        network: "Voice typing needs an internet connection. Check your connection and try again.",
        "no-speech": `No ${language} speech was detected. Please try speaking again.`,
      }[error] || `Could not recognize ${language} speech. Please try again or type your message.`;
      showBanner(message);
    };

    rec.onend = () => {
      btnEl.classList.remove("listening");
      activeRecognition = null;
      const text = (finalTranscript || (inputEl ? inputEl.value : "")).trim();
      if (text && typeof onFinalText === "function") {
        onFinalText(text);
      }
    };

    rec.start();
  }

  window.ArogyaVoice = {
    speakText,
    stopSpeaking,
    setShrunk,
    isShrunk: () => isShrunk,
    playEmergencyTone,
    startSpeechToText,
    isEnabled: () => voiceEnabled,
    prepareAudioPlayback,
    setEnabled: (val) => {
      voiceEnabled = !!val;
      localStorage.setItem("arogya_voice_enabled", voiceEnabled ? "1" : "0");
      if (!voiceEnabled) stopSpeaking();
    },
    replayLast: () => {
      if (lastSpokenText) speakText(lastSpokenText, lastSpokenLang);
    },
  };

  if ("speechSynthesis" in window) {
    window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
  }
})();

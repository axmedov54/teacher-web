// Jonli dars sahifasi: LiveKit (WebRTC) ulanishi, kamera/mikrofon/ekran boshqaruvi va guruh chati.
// Ruxsatlar bu yerda emas, serverda tekshiriladi: token faqat shu guruh a’zosiga beriladi.
(() => {
  const root = document.getElementById("live-room");
  const { Room, RoomEvent, Track, DisconnectReason, ConnectionState, VideoPreset, VideoQuality, createLocalVideoTrack, createAudioAnalyser } = LivekitClient;
  const $ = (id) => document.getElementById(id);
  const isTeacher = root.dataset.teacher === "1";
  const csrf = root.querySelector("[name=csrfmiddlewaretoken]").value;

  let room = null;
  let finished = false;      // dars tugadi yoki ruxsat yo‘q — qayta ulanilmaydi
  let connecting = false;
  let retryTimer = null;
  let retryCount = 0;
  const wanted = { mic: false, camera: false }; // qayta ulanganda tiklanadi

  // ---------- Sozlamalar (shu brauzerda eslab qolinadi) ----------
  // Tanlangan o‘lcham — yuqori chegara: kamera yoki ekran undan kichik bo‘lsa, o‘zining eng katta o‘lchami olinadi.
  const SIZES = { 720: [1280, 720], 1080: [1920, 1080], 1440: [2560, 1440], 2160: [3840, 2160], 2880: [5120, 2880] };
  const settings = { cameraSize: "2880", screenSize: "2880", cameraId: "", micId: "", watch: "auto" };
  try { Object.assign(settings, JSON.parse(localStorage.getItem("live-settings"))); } catch { /* saqlash o‘chirilgan */ }

  function saveSetting(name, value) {
    settings[name] = value;
    try { localStorage.setItem("live-settings", JSON.stringify(settings)); } catch { /* saqlash o‘chirilgan */ }
  }

  // ---------- Server bilan aloqa ----------
  class LessonOver extends Error {}

  async function request(url, body) {
    const response = await fetch(url, {
      method: body ? "POST" : "GET", body, redirect: "manual", cache: "no-store",
      headers: body ? { "X-CSRFToken": csrf } : {},
    });
    if (response.type === "opaqueredirect") throw new LessonOver("Hisobdan chiqilgan. Qaytadan kiring.");
    if (response.status === 410) throw new LessonOver("Jonli dars tugadi.");
    if (response.status === 403 || response.status === 404) throw new LessonOver("Bu darsga kirish huquqingiz yo‘q.");
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "Server javob bermadi.");
    return data;
  }

  // ---------- Xabar va qoplama ----------
  function notice(text) {
    $("notice").textContent = text || "";
    $("notice").hidden = !text;
  }

  function overlay(text, buttonText, onClick) {
    $("overlay").hidden = !text;
    $("overlay-text").textContent = text || "";
    $("overlay-button").hidden = !buttonText;
    $("overlay-button").textContent = buttonText || "";
    $("overlay-button").onclick = onClick || null;
  }

  function finish(text) {
    if (finished) return;
    finished = true;
    clearTimeout(retryTimer);
    room?.disconnect();
    render();
    $("chat-form").querySelectorAll("textarea, button").forEach((element) => { element.disabled = true; });
    overlay(text, "Jonli darslar sahifasiga", () => location.assign("/live/"));
  }

  // ---------- Ulanish va qayta ulanish ----------
  async function connect() {
    if (finished || connecting) return;
    connecting = true;
    clearTimeout(retryTimer);
    overlay(retryCount ? "Aloqa uzildi. Qayta ulanmoqda…" : "Ulanmoqda…");
    try {
      const { url, token } = await request(root.dataset.tokenUrl, new FormData());
      if (finished) return;
      room = createRoom();
      await room.connect(url, token);
      if (finished) { room.disconnect(); return; }
      retryCount = 0;
      overlay("");
      updateAudioButton();
      if (isTeacher) await restoreDevices();
    } catch (error) {
      if (error instanceof LessonOver) finish(error.message);
      else retryLater();
    } finally {
      connecting = false;
      render();
    }
  }

  function retryLater() {
    if (finished) return;
    const delay = Math.min(1000 * 2 ** retryCount, 15000);
    retryCount += 1;
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, delay);
    overlay("Aloqa yo‘q. Avtomatik qayta ulanamiz…", "Hozir qayta ulanish", connect);
  }

  function createRoom() {
    // adaptiveStream o‘rniga o‘zimiz tanlaymiz (applyWatchQuality): u Retina ekranda kichik, xira nusxani so‘raydi.
    const next = new Room({ dynacast: true, audioCaptureDefaults: settings.micId ? { deviceId: settings.micId } : undefined });
    const current = (handler) => (...args) => { if (room === next) handler(...args); };
    for (const event of [RoomEvent.TrackMuted, RoomEvent.TrackUnmuted, RoomEvent.LocalTrackPublished, RoomEvent.LocalTrackUnpublished, RoomEvent.TrackUnpublished,
      RoomEvent.ParticipantConnected, RoomEvent.ParticipantDisconnected, RoomEvent.ConnectionStateChanged]) next.on(event, current(render));
    next.on(RoomEvent.TrackSubscribed, current((track) => {
      if (track.kind === Track.Kind.Audio) $("audio").append(track.attach());
      render();
    }));
    next.on(RoomEvent.TrackUnsubscribed, (track) => {
      if (track.kind === Track.Kind.Audio) track.detach().forEach((element) => element.remove());
      current(render)();
    });
    next.on(RoomEvent.AudioPlaybackStatusChanged, current(updateAudioButton));
    // Qisqa uzilishlarni LiveKit o‘zi tiklaydi; uzoq uzilishda Disconnected keladi va yangi token olinadi.
    next.on(RoomEvent.Reconnecting, current(() => overlay("Internet aloqasi sust. Qayta ulanmoqda…")));
    next.on(RoomEvent.Reconnected, current(() => overlay("")));
    next.on(RoomEvent.Disconnected, current((reason) => {
      render();
      if (finished || connecting) return;
      if (reason === DisconnectReason.DUPLICATE_IDENTITY) {
        overlay("Dars shu hisob bilan boshqa oyna yoki qurilmada ochildi.", "Shu yerda davom etish", connect);
        return;
      }
      if (isTeacher && sharingScreen) notice("Aloqa uzilgani uchun ekran ulashish to‘xtadi. Ulangach, uni qayta yoqing.");
      retryCount = Math.max(retryCount, 1);
      connect();
    }));
    return next;
  }

  addEventListener("online", () => { if (!room || room.state === ConnectionState.Disconnected) connect(); });
  // Orqaga/oldinga tugmasi bilan keshdan qaytganda sahifa uzilgan holatda bo‘ladi.
  addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });

  // ---------- Video ----------
  const shown = new Map(); // <video> elementi → unga ulangan track
  let sharingScreen = false;

  function show(element, track) {
    const previous = shown.get(element);
    if (previous !== track) {
      previous?.detach(element);
      track?.attach(element);
      if (track) element.muted = true; // ovoz alohida <audio> orqali chiqadi
      shown.set(element, track);
    }
    element.hidden = !track;
  }

  function render() {
    const connected = !finished && room?.state === ConnectionState.Connected;
    $("live-badge").classList.toggle("offline", !connected);
    $("live-badge-text").textContent = finished ? "TUGADI" : connected ? "JONLI" : "ULANMOQDA…";
    const students = room ? [...room.remoteParticipants.values()] : [];
    const teacher = isTeacher ? room?.localParticipant : room?.remoteParticipants.get(root.dataset.teacherIdentity);
    const live = (source) => {
      const publication = finished ? null : teacher?.getTrackPublication(source);
      return publication?.track && !publication.isMuted ? publication.track : null;
    };
    const screen = live(Track.Source.ScreenShare);
    const camera = live(Track.Source.Camera);
    const main = screen || camera;
    // Avval bo‘shatamiz, keyin ulaymiz: bitta trek ikki elementda qolib ketmasin.
    show($("pip-video"), screen ? camera : null);
    show($("main-video"), main);
    $("main-video").classList.toggle("mirror", isTeacher && main === camera);
    $("pip-video").classList.toggle("mirror", isTeacher);
    $("placeholder").hidden = Boolean(main);
    showMicState(connected && teacher ? live(Track.Source.Microphone) : undefined);
    if (!isTeacher) {
      watched = { main: teacher?.getTrackPublication(screen ? Track.Source.ScreenShare : Track.Source.Camera), pip: teacher?.getTrackPublication(Track.Source.Camera) };
      applyWatchQuality();
      return;
    }

    if (connected) sharingScreen = Boolean(screen);
    setButton($("mic"), Boolean(live(Track.Source.Microphone)), "Mikrofonni o‘chirish", "Mikrofonni yoqish", connected);
    setButton($("camera"), Boolean(camera), "Kamerani o‘chirish", "Kamerani yoqish", connected);
    setButton($("screen"), Boolean(screen), "Ulashishni to‘xtatish", "Ekranni ulashish", connected);
    $("student-count").textContent = students.length;
    $("student-list").replaceChildren(...students.map((person) => {
      const item = document.createElement("li");
      item.textContent = person.name || person.identity;
      return item;
    }));
  }

  // ---------- Mikrofon holati: o‘chiqligi yoki ovoz kirmayotgani darhol bilinsin ----------
  let meter = null;

  // `track`: trek — yoqilgan, null — o‘chiq, undefined — hali noma’lum.
  function showMicState(track) {
    $("mic-state").hidden = track === undefined;
    if (!isTeacher) {
      setMicText(track ? "🎙 O‘qituvchining mikrofoni yoqilgan" : "🔇 O‘qituvchining mikrofoni o‘chiq", !track);
      return;
    }
    const source = track?.mediaStreamTrack; // boshqa mikrofon tanlansa almashadi
    if (meter?.source !== source) {
      meter?.cleanup();
      meter = source ? { source, ...createAudioAnalyser(track, { cloneTrack: true }), startedAt: Date.now(), heard: false } : null;
    }
    $("mic-level").hidden = !meter;
    if (meter) showMicLevel();
    else setMicText("🔇 Mikrofon o‘chiq — o‘quvchilar sizni eshitmayapti", true);
  }

  function setMicText(text, warning) {
    const state = $("mic-state");
    if (state.textContent !== text) state.textContent = text; // ekran o‘quvchi dastur bir xil matnni takrorlamasin
    state.classList.toggle("warning", warning);
  }

  function showMicLevel() {
    if (!meter) return;
    const volume = meter.calculateVolume();
    if (volume > 0.02) meter.heard = true;
    const silent = !meter.heard && Date.now() - meter.startedAt > 6000;
    $("mic-level").value = Math.min(1, volume * 2);
    setMicText(silent ? "⚠️ Mikrofondan ovoz kelmayapti. Gapirib ko‘ring yoki pastdagi sozlamadan boshqa mikrofon tanlang." : "🎙 Mikrofon yoqilgan", silent);
  }
  if (isTeacher) setInterval(showMicLevel, 150);

  function setButton(button, on, onText, offText, enabled) {
    button.setAttribute("aria-pressed", String(on));
    button.textContent = on ? onText : offText;
    button.disabled = !enabled || button.dataset.busy === "1";
  }

  // ---------- O‘quvchi: qaysi sifatdagi nusxani olish ----------
  let watched = {};
  const WATCH_QUALITY = { high: VideoQuality.HIGH, medium: VideoQuality.MEDIUM, low: VideoQuality.LOW };

  function applyWatchQuality() {
    for (const [element, publication] of [[$("main-video"), watched.main], [$("pip-video"), watched.pip]]) {
      if (element.hidden || !publication?.track) continue;
      publication.setEnabled(!document.hidden); // boshqa tabda turganda video trafigi sarflanmaydi, ovoz davom etadi
      if (settings.watch !== "auto") publication.setVideoQuality(WATCH_QUALITY[settings.watch]);
      else if (element.clientWidth) {
        // Ekrandagi haqiqiy piksellar soni: kattaroq nusxa foydasiz, kichikrog‘i xira.
        publication.setVideoDimensions({ width: Math.ceil(element.clientWidth * devicePixelRatio), height: Math.ceil(element.clientHeight * devicePixelRatio) });
      }
    }
  }
  if (!isTeacher) {
    new ResizeObserver(applyWatchQuality).observe($("stage"));
    document.addEventListener("visibilitychange", applyWatchQuality);
    // iPhone’da to‘liq ekran tizim pleyerida ochiladi va sahifadagi o‘lcham o‘zgarmaydi.
    $("main-video").addEventListener("webkitbeginfullscreen", () => { if (settings.watch === "auto") watched.main?.setVideoQuality(VideoQuality.HIGH); });
    $("main-video").addEventListener("webkitendfullscreen", applyWatchQuality);
    $("watch-quality").value = settings.watch;
    $("watch-quality").addEventListener("change", (event) => { saveSetting("watch", event.target.value); applyWatchQuality(); });
  }

  // ---------- Haqiqiy sifat ko‘rsatkichi ----------
  let lastStats = null;

  async function showStats() {
    const track = shown.get($("main-video"));
    let text = "";
    if (!finished && track) {
      const reports = isTeacher ? await track.getSenderStats().catch(() => []) : [await track.getReceiverStats().catch(() => null)].filter(Boolean);
      const best = reports.filter((item) => item.frameWidth && (!isTeacher || item.framesPerSecond)).sort((a, b) => b.frameWidth - a.frameWidth)[0];
      const bytes = reports.reduce((sum, item) => sum + (item.bytesSent ?? item.bytesReceived ?? 0), 0);
      const now = performance.now();
      const bits = lastStats?.track === track && bytes >= lastStats.bytes ? ((bytes - lastStats.bytes) * 8) / ((now - lastStats.now) / 1000) : 0;
      lastStats = { track, bytes, now };
      if (best) {
        const rate = bits ? ` · ${(bits / 1e6).toFixed(1)} Mbit/s` : "";
        text = `${isTeacher ? "Yuborilayotgan" : "Ko‘rilayotgan"} video: ${best.frameWidth}×${best.frameHeight}${rate}`;
        const limits = reports.map((item) => item.qualityLimitationReason);
        if (limits.includes("bandwidth")) text += " · internet tezligi sifatni cheklayapti";
        else if (limits.includes("cpu")) text += " · kompyuter ulgurmayapti, sozlamadan pastroq sifat tanlang";
      }
    }
    $("stats").textContent = text;
  }
  setInterval(showStats, 2000);

  $("fullscreen").addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else if ($("stage").requestFullscreen) $("stage").requestFullscreen().catch(() => {});
    else $("main-video").webkitEnterFullscreen?.(); // iPhone
  });

  // ---------- O‘quvchi: ovoz (brauzer avtomatik ijroni bloklashi mumkin) ----------
  function updateAudioButton() {
    if (!isTeacher) $("unmute").hidden = !room || room.canPlaybackAudio;
  }
  $("unmute")?.addEventListener("click", () => room.startAudio().then(updateAudioButton, () => {}));

  // ---------- O‘qituvchi: kamera, mikrofon, ekran ----------
  function deviceError(error, name) {
    if (!navigator.mediaDevices) return `${name} ishlashi uchun sayt HTTPS orqali ochilishi kerak.`;
    if (error.name === "NotAllowedError" && /system/i.test(error.message)) return `${name}ni kompyuter bloklagan. Tizim sozlamalari → Privacy & Security bo‘limida brauzerga ruxsat bering va brauzerni qayta oching.`;
    if (error.name === "NotAllowedError") return `${name}ga ruxsat berilmadi. Brauzer manzil satridagi belgidan ruxsat bering va qayta urinib ko‘ring.`;
    if (error.name === "NotFoundError") return `${name} topilmadi. Qurilma ulanganini tekshiring.`;
    if (error.name === "NotReadableError") return `${name}ni boshqa dastur band qilgan bo‘lishi mumkin. Uni yopib, qayta urinib ko‘ring.`;
    return `${name}ni yoqib bo‘lmadi: ${error.message}`;
  }

  // LiveKit standarti ekran uchun har doim 2,5 Mbit/s beradi; bizda bitreyt haqiqiy o‘lchamga qarab o‘sadi
  // (1080p ≈ 5, 4K ≈ 14, 5K ≈ 22 Mbit/s). Internet yetmasa WebRTC o‘zi pasaytiradi.
  const bitrateFor = (width, height) => Math.round(5_000_000 * ((width * height) / (1920 * 1080)) ** 0.75);

  function publishOptions(track, source) {
    const { width, height } = track.mediaStreamTrack.getSettings();
    const isScreen = source === Track.Source.ScreenShare;
    const maxFramerate = isScreen && width * height > 2560 * 1440 ? 15 : 30;
    // Sekin internet yoki kichik ekranli o‘quvchilar uchun kichikroq nusxalar.
    const targets = height > 1440 ? [720, 1440] : height > 720 ? [360, 720] : [360];
    const layers = targets.filter((target) => target < height).map((target) => {
      const layerWidth = Math.round((width * target) / height / 2) * 2;
      // Zaxira 360p nusxa ozgina joy olsin: sekin internetda qolgan tezlik asosiy tasvirga yetadi.
      return new VideoPreset(layerWidth, target, target === 360 ? 350_000 : bitrateFor(layerWidth, target), maxFramerate);
    });
    const encoding = { maxBitrate: bitrateFor(width, height), maxFramerate };
    return isScreen
      ? { source, simulcast: true, screenShareEncoding: encoding, screenShareSimulcastLayers: layers, degradationPreference: "maintain-resolution" }
      : { source, simulcast: true, videoEncoding: encoding, videoSimulcastLayers: layers };
  }

  function resolution(size) {
    const [width, height] = SIZES[size] || SIZES[2880];
    return { width, height, frameRate: 30 };
  }

  // Safari’da ekran o‘lchamiga har qanday cheklov sifatni tushirib yuboradi; 0 — cheklovsiz, ekranning o‘z o‘lchami.
  const isSafari = /^((?!chrome|crios|android|edg).)*safari/i.test(navigator.userAgent);
  const screenResolution = () => (isSafari && settings.screenSize === "2880" ? { width: 0, height: 0, frameRate: 30 } : resolution(settings.screenSize));

  async function setCamera(on) {
    const me = room.localParticipant;
    const current = me.getTrackPublication(Track.Source.Camera)?.track;
    if (current) await me.unpublishTrack(current, true);
    if (!on) return;
    const track = await createLocalVideoTrack({ resolution: resolution(settings.cameraSize), deviceId: settings.cameraId || undefined });
    try {
      await me.publishTrack(track, publishOptions(track, Track.Source.Camera));
    } catch (error) {
      track.stop();
      throw error;
    }
  }

  // Internet sekin bo‘lsa, avval ovoz o‘tsin: video ovozni siqib chiqarmasin.
  const MIC_PUBLISH = { audioPreset: { maxBitrate: 48_000, priority: "high" } };

  async function setDevice(kind, on) {
    try {
      await (kind === "mic" ? room.localParticipant.setMicrophoneEnabled(on, undefined, MIC_PUBLISH) : setCamera(on));
      wanted[kind] = on;
    } catch (error) {
      wanted[kind] = false;
      notice(deviceError(error, kind === "mic" ? "Mikrofon" : "Kamera"));
    }
  }

  async function restoreDevices() {
    if (wanted.mic) await setDevice("mic", true);
    if (wanted.camera) await setDevice("camera", true);
  }

  async function toggleScreen(on) {
    try {
      const me = room.localParticipant;
      if (!on) { await me.setScreenShareEnabled(false); return; }
      const tracks = await me.createScreenTracks({
        audio: true, contentHint: "detail", selfBrowserSurface: "exclude", surfaceSwitching: "include", resolution: screenResolution(),
      });
      try {
        for (const track of tracks) {
          await me.publishTrack(track, track.kind === Track.Kind.Video ? publishOptions(track, Track.Source.ScreenShare) : { source: track.source });
        }
      } catch (error) {
        tracks.forEach((track) => track.stop());
        throw error;
      }
    } catch (error) {
      // Foydalanuvchi oynani tanlamay yopsa ham NotAllowedError keladi — bu xato emas.
      if (error.name !== "NotAllowedError") notice(deviceError(error, "Ekran ulashish"));
      else if (/system/i.test(error.message)) notice("Tizim sozlamalarida brauzerga ekranni yozib olish ruxsatini bering va brauzerni qayta oching.");
    }
  }

  // Oynani qayta tanlatmasdan, ulashilayotgan ekranni yangi o‘lchamda qayta yuboradi.
  async function resizeScreen() {
    const me = room.localParticipant;
    const track = me.getTrackPublication(Track.Source.ScreenShare)?.track;
    if (!track) return;
    const { width, height } = resolution(settings.screenSize);
    await track.mediaStreamTrack.applyConstraints({ width: { ideal: width }, height: { ideal: height }, frameRate: 30 });
    await me.unpublishTrack(track, false);
    await me.publishTrack(track, publishOptions(track, Track.Source.ScreenShare));
  }

  async function fillDevices() {
    for (const [id, kind, name] of [["camera-device", "videoinput", "Kamera"], ["mic-device", "audioinput", "Mikrofon"]]) {
      const devices = await Room.getLocalDevices(kind, false).catch(() => []);
      const options = devices.filter((device) => device.deviceId && device.deviceId !== "default").map((device, index) => new Option(device.label || `${name} ${index + 1}`, device.deviceId));
      $(id).replaceChildren(new Option("Standart", ""), ...options);
      $(id).value = settings[kind === "videoinput" ? "cameraId" : "micId"];
      if ($(id).selectedIndex < 0) $(id).value = "";
    }
  }

  if (isTeacher) {
    // Sozlama o‘zgarsa, yoqilgan qurilma darhol yangi sozlama bilan qayta ishga tushadi.
    const bindSetting = (id, name, apply) => {
      if (name in settings) $(id).value = settings[name];
      $(id).addEventListener("change", async () => {
        saveSetting(name, $(id).value);
        if (room?.state !== ConnectionState.Connected) return;
        $(id).disabled = true;
        notice("");
        try { await apply(); } catch (error) { notice(`Sozlama qo‘llanmadi: ${error.message}`); }
        $(id).disabled = false;
        render();
      });
    };
    const restartCamera = async () => { if (wanted.camera) await setDevice("camera", true); };
    bindSetting("camera-size", "cameraSize", restartCamera);
    bindSetting("camera-device", "cameraId", restartCamera);
    bindSetting("screen-size", "screenSize", resizeScreen);
    bindSetting("mic-device", "micId", () => room.switchActiveDevice("audioinput", settings.micId || "default"));
    $("settings").addEventListener("toggle", fillDevices);
    navigator.mediaDevices?.addEventListener("devicechange", fillDevices);

    const bind = (id, action) => $(id).addEventListener("click", async () => {
      const button = $(id);
      const turnOn = button.getAttribute("aria-pressed") !== "true";
      button.dataset.busy = "1";
      button.disabled = true;
      notice("");
      await action(turnOn);
      button.dataset.busy = "";
      render();
    });
    bind("mic", (on) => setDevice("mic", on));
    bind("camera", (on) => setDevice("camera", on));
    bind("screen", toggleScreen);
    // Mobil brauzerlarda ekran ulashish API’si yo‘q.
    if (!navigator.mediaDevices?.getDisplayMedia) $("screen").hidden = true;
    if (!navigator.mediaDevices) notice("Kamera va mikrofon ishlashi uchun sayt HTTPS orqali ochilishi kerak.");
    $("end-form").addEventListener("submit", (event) => {
      if (!confirm("Jonli dars hamma uchun tugatilsinmi?")) event.preventDefault();
    });
  }

  // ---------- Guruh chati va dars holati ----------
  const seen = new Set();
  let lastId = 0;

  function addMessage(message) {
    if (seen.has(message.id)) return;
    seen.add(message.id);
    const list = $("chat-list");
    const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
    const item = document.createElement("article");
    item.className = `chat-message${message.mine ? " mine" : ""}`;
    const author = document.createElement("small");
    author.textContent = `${message.sender} · ${message.time}`;
    const text = document.createElement("p");
    text.textContent = message.text;
    item.append(author, text);
    list.append(item);
    if (atBottom || message.mine) list.scrollTop = list.scrollHeight;
  }

  async function poll() {
    if (finished) return;
    try {
      const { messages } = await request(`${root.dataset.stateUrl}?after=${lastId}`);
      for (const message of messages) {
        addMessage(message);
        lastId = Math.max(lastId, message.id);
      }
    } catch (error) {
      if (error instanceof LessonOver) { finish(error.message); return; }
    }
    setTimeout(poll, 3000);
  }

  $("chat-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const button = form.querySelector("button");
    if (button.disabled || !form.text.value.trim()) return;
    button.disabled = true;
    try {
      addMessage(await request(root.dataset.messageUrl, new FormData(form)));
      form.reset();
      notice("");
    } catch (error) {
      if (error instanceof LessonOver) { finish(error.message); return; }
      notice("Xabar yuborilmadi. Internetni tekshirib, qayta yuboring.");
    }
    button.disabled = false;
  });
  $("chat-form").text.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && matchMedia("(pointer: fine)").matches) {
      event.preventDefault();
      event.target.form.requestSubmit();
    }
  });

  render();
  connect();
  poll();
})();

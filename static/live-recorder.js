// Jonli darsni o‘qituvchining brauzerida yozib, bo‘lak-bo‘lak fayl xotirasiga yuklaydi.
// Sahnadagi asosiy tasvir (ekran yoki kamera), kichik kamera va hamma ovozlar bitta videoga birlashtiriladi.
(() => {
  const WIDTH = 1920;
  const HEIGHT = 1080;
  const FPS = 15;
  const VIDEO_BITS = 700_000; // soatiga ≈ 330 MB; matnli, kam o‘zgaradigan ekranda ancha kam
  const AUDIO_BITS = 48_000;
  const PART_SIZE = 5 * 1024 * 1024; // S3: oxirgisidan boshqa bo‘laklar 5 MB dan kichik bo‘lmasligi kerak
  const TAIL_EVERY = 60_000; // to‘lmagan bo‘lak ham shu oraliqda yuklanadi: brauzer yopilsa, ko‘pi bilan 1 daqiqa yo‘qoladi
  const HEAD_EVERY = 300_000; // vaqt chizig‘i shu oraliqda yangilanadi: dars to‘satdan uzilsa ham videoni o‘tkazib bo‘lsin
  const TYPES = ["video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/mp4;codecs=avc1.42E028,mp4a.40.2", "video/mp4"];

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const form = (values) => {
    const body = new FormData();
    for (const [name, value] of Object.entries(values)) body.set(name, value);
    return body;
  };

  // ---------- WebM: davomiylik va o‘tkazish (seek) jadvali ----------
  // MediaRecorder faylga bularni yozmaydi, natijada pleyerda vaqt ko‘rinmaydi va videoni oldinga o‘tkazib bo‘lmaydi.
  // Yozuv tugagach, birinchi bo‘lak boshiga ikkalasini qo‘shib, shu bo‘lakni qayta yuklaymiz.
  const bytesOf = (value, length) => {
    const out = new Uint8Array(length);
    for (let i = length - 1; i >= 0; i -= 1) { out[i] = value % 256; value = Math.floor(value / 256); }
    return out;
  };
  const join = (...parts) => {
    const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
    let at = 0;
    for (const part of parts) { out.set(part, at); at += part.length; }
    return out;
  };
  const element = (id, ...content) => {
    const body = join(...content);
    const size = bytesOf(body.length, 8);
    size[0] = 0x01; // 8 baytli uzunlik: sarlavha o‘lchami qiymatlarga bog‘liq bo‘lmaydi
    return join(Uint8Array.from(id), size, body);
  };

  function readElement(data, at) {
    const idLength = Math.clz32(data[at]) - 23;
    const sizeAt = at + idLength;
    const sizeLength = Math.clz32(data[sizeAt]) - 23;
    if (idLength > 4 || sizeLength > 8) throw new Error("WebM buzilgan");
    let id = 0;
    for (let i = 0; i < idLength; i += 1) id = id * 256 + data[at + i];
    let size = data[sizeAt] - 2 ** (8 - sizeLength);
    let unknown = size === 2 ** (8 - sizeLength) - 1;
    for (let i = 1; i < sizeLength; i += 1) { size = size * 256 + data[sizeAt + i]; unknown &&= data[sizeAt + i] === 255; }
    const start = sizeAt + sizeLength;
    return { id, start, at, end: unknown ? null : start + size };
  }

  function* children(data, start, end) {
    for (let at = start; at < end;) {
      const item = readElement(data, at);
      yield item;
      if (item.end === null) return;
      at = item.end;
    }
  }

  function videoTrackNumber(data, start, end) {
    for (const entry of children(data, start, end)) {
      if (entry.id !== 0xAE) continue;
      const value = (id) => { const item = [...children(data, entry.start, entry.end)].find((child) => child.id === id); return item && data[item.end - 1]; };
      if (value(0x83) === 1) return value(0xD7);
    }
    return 1;
  }

  // `head` — birinchi klastergacha bo‘lgan baytlar, `clusters` — [{ at, time }].
  function seekableHead(head, clusters, duration) {
    const [, segment] = [...children(head, 0, head.length)];
    const top = [...children(head, segment.start, head.length)];
    const info = top.find((item) => item.id === 0x1549A966);
    const tracks = top.find((item) => item.id === 0x1654AE6B);
    const infoBody = [...children(head, info.start, info.end)].filter((item) => item.id !== 0x4489 && item.id !== 0xEC).map((item) => head.slice(item.at, item.end));
    const float = new Uint8Array(8);
    new DataView(float.buffer).setFloat64(0, duration);
    const videoTrack = videoTrackNumber(head, tracks.start, tracks.end);
    const build = (shift) => join(
      head.slice(0, segment.start),
      element([0x15, 0x49, 0xA9, 0x66], ...infoBody, element([0x44, 0x89], float)),
      head.slice(tracks.at, tracks.end),
      element([0x1C, 0x53, 0xBB, 0x6B], ...clusters.map(({ at, time }) => element([0xBB],
        element([0xB3], bytesOf(time, 8)),
        element([0xB7], element([0xF7], bytesOf(videoTrack, 1)), element([0xF1], bytesOf(at + shift - segment.start, 8)))))),
    );
    return build(build(0).length - head.length);
  }

  // Kelayotgan oqimni elementma-element o‘qib, kalit kadrlar joyini yig‘adi: o‘tkazish faqat kalit kadrdan boshlanishi mumkin.
  class KeyFrameFinder {
    constructor() {
      this.clusters = []; // kalit kadrli klasterlar: { at, time }
      this.headEnd = null; // birinchi klaster boshlanadigan joy
      this.data = new Uint8Array(0);
      this.offset = 0; // `data` boshining fayldagi o‘rni
      this.next = 0; // keyingi elementning fayldagi o‘rni
    }

    add(chunk) {
      const skipped = Math.min(this.data.length, Math.max(0, this.next - this.offset));
      this.data = join(this.data.slice(skipped), chunk);
      this.offset += skipped;
      for (;;) {
        const at = this.next - this.offset;
        if (at + 24 > this.data.length) return; // sarlavhasi to‘liq kelmagan bo‘lishi mumkin: keyingi bo‘lakni kutamiz
        const { id, start, end } = readElement(this.data, at);
        if (id === 0x1F43B675) {
          this.cluster = { at: this.next, time: 0, found: false };
          this.headEnd ??= this.next;
        } else if (id === 0xE7) {
          this.cluster.time = this.data.slice(start, end).reduce((sum, byte) => sum * 256 + byte, 0);
        } else if (id === 0xA3 && !this.cluster.found && this.data[start] === 0x80 + this.videoTrack && this.data[start + 3] & 0x80) {
          this.cluster.found = true;
          const shift = new DataView(this.data.buffer, this.data.byteOffset + start + 1, 2).getInt16(0);
          this.clusters.push({ at: this.cluster.at, time: this.cluster.time + shift });
        } else if (id === 0x1654AE6B) {
          if (end > this.data.length) return;
          this.videoTrack = videoTrackNumber(this.data, start, end);
        }
        // Segment va klasterning ichiga kiramiz, qolgan elementlardan sakrab o‘tamiz.
        this.next = this.offset + (id === 0x18538067 || id === 0x1F43B675 ? start : end);
      }
    }
  }

  // ---------- Yozib olish ----------
  class LiveRecorder {
    // scene() → { videos: [asosiy, kichik], title }, sounds() → MediaStreamTrack[]
    constructor({ scene, sounds, request, startUrl, onChange }) {
      Object.assign(this, { scene, sounds, request, startUrl, onChange });
      this.session = null;
      this.state = "idle"; // idle | starting | recording | saving | failed
    }

    static get supported() {
      return Boolean(window.MediaRecorder && HTMLCanvasElement.prototype.captureStream && TYPES.some((type) => MediaRecorder.isTypeSupported(type)));
    }

    setState(state, error = "") {
      this.state = state;
      this.onChange(state, error);
    }

    get active() { return ["starting", "recording", "saving"].includes(this.state); }

    async start() {
      if (this.state !== "idle") return;
      this.setState("starting");
      const mimeType = TYPES.find((type) => MediaRecorder.isTypeSupported(type));
      try {
        const { id } = await this.request(this.startUrl, form({ type: mimeType.split(";")[0] }));
        if (this.state !== "starting") return; // dars shu orada tugagan
        this.session = this.record(id, mimeType);
        this.setState("recording");
        this.updateSounds();
      } catch (error) {
        if (this.state !== "starting") return;
        this.setState("failed", error.message);
        if (!error.final) setTimeout(() => { if (this.state === "failed") { this.state = "idle"; this.start(); } }, 60_000);
      }
    }

    record(id, mimeType) {
      const canvas = Object.assign(document.createElement("canvas"), { width: WIDTH, height: HEIGHT });
      const context = canvas.getContext("2d", { alpha: false });
      const audio = new AudioContext();
      const output = audio.createMediaStreamDestination();
      // Jimlikda ham ovoz yo‘lagi uzluksiz bo‘lsin, aks holda ovoz va tasvir bir-biridan siljib ketadi.
      const silence = audio.createConstantSource();
      silence.offset.value = 0;
      silence.connect(output);
      silence.start();
      const video = canvas.captureStream(FPS);
      const recorder = new MediaRecorder(new MediaStream([...video.getVideoTracks(), ...output.stream.getAudioTracks()]), {
        mimeType, videoBitsPerSecond: VIDEO_BITS, audioBitsPerSecond: AUDIO_BITS, videoKeyFrameIntervalDuration: 10_000,
      });
      // Boshqa oynaga o‘tilganda brauzer sahifa taymerlarini sekinlashtiradi, Worker’nikini esa yo‘q.
      const clockUrl = URL.createObjectURL(new Blob([`setInterval(() => postMessage(0), ${1000 / FPS})`], { type: "text/javascript" }));
      const clock = new Worker(clockUrl);
      URL.revokeObjectURL(clockUrl);
      const session = {
        id, audio, output, recorder, clock, video, sources: new Map(), startedAt: performance.now(),
        chunks: [], size: 0, number: 1, first: null, tailAt: performance.now(), headAt: performance.now(), stopped: false, dead: false, uploads: Promise.resolve(),
        finder: mimeType.startsWith("video/webm") ? new KeyFrameFinder() : null, scan: Promise.resolve(),
      };
      clock.onmessage = () => this.draw(context);
      this.draw(context);
      recorder.ondataavailable = ({ data }) => this.collect(session, data);
      recorder.start(2000);
      return session;
    }

    draw(context) {
      const { videos: [main, small], title } = this.scene();
      const ready = (video) => video && !video.hidden && video.readyState >= 2 && video.videoWidth;
      context.fillStyle = "#10151f";
      context.fillRect(0, 0, WIDTH, HEIGHT);
      if (ready(main)) {
        const scale = Math.min(WIDTH / main.videoWidth, HEIGHT / main.videoHeight);
        const [width, height] = [main.videoWidth * scale, main.videoHeight * scale];
        context.drawImage(main, (WIDTH - width) / 2, (HEIGHT - height) / 2, width, height);
      } else {
        context.fillStyle = "#c3ccda";
        context.font = "600 48px system-ui, sans-serif";
        context.textAlign = "center";
        context.fillText(title, WIDTH / 2, HEIGHT / 2);
      }
      if (ready(small)) {
        const width = 360;
        const height = Math.min(360, (width * small.videoHeight) / small.videoWidth);
        context.drawImage(small, WIDTH - width - 24, HEIGHT - height - 24, width, height);
      }
    }

    // Mikrofon, ekran ovozi yoki o‘quvchi qo‘shilganda/chiqqanda chaqiriladi.
    updateSounds() {
      const session = this.session;
      if (!session || session.stopped) return;
      if (session.audio.state === "suspended") session.audio.resume().catch(() => {});
      const tracks = new Set(this.sounds().filter((track) => track?.readyState === "live"));
      for (const [track, source] of session.sources) {
        if (!tracks.has(track)) { source.disconnect(); session.sources.delete(track); }
      }
      for (const track of tracks) {
        if (session.sources.has(track)) continue;
        const source = session.audio.createMediaStreamSource(new MediaStream([track]));
        source.connect(session.output);
        session.sources.set(track, source);
      }
    }

    collect(session, data) {
      if (!data.size) return;
      session.chunks.push(data);
      session.size += data.size;
      if (session.finder) session.scan = session.scan.then(async () => session.finder.add(new Uint8Array(await data.arrayBuffer())));
      const full = session.size >= PART_SIZE;
      if (!full && performance.now() - session.tailAt < TAIL_EVERY) return;
      this.queuePart(session, full);
    }

    queuePart(session, full) {
      const part = new Blob(session.chunks);
      const { number } = session;
      if (number === 1) session.first = part;
      session.tailAt = performance.now();
      if (full) Object.assign(session, { chunks: [], size: 0, number: number + 1 });
      const refreshHead = number === 1 || session.stopped || performance.now() - session.headAt > HEAD_EVERY;
      if (refreshHead) session.headAt = performance.now();
      const duration = session.headAt - session.startedAt;
      session.uploads = session.uploads.then(async () => {
        if (number > 1) await this.upload(session, number, part);
        if (refreshHead) await this.upload(session, 1, await this.withHead(session, duration));
      });
    }

    // Birinchi bo‘lakning davomiylik va o‘tkazish jadvali qo‘shilgan nusxasi.
    async withHead(session, duration) {
      await session.scan;
      const { clusters = [], headEnd } = session.finder ?? {};
      if (!clusters.length) return session.first;
      try {
        const first = new Uint8Array(await session.first.arrayBuffer());
        return new Blob([seekableHead(first.slice(0, headEnd), clusters, duration), first.slice(headEnd)]);
      } catch (error) {
        console.warn("Davomiylik yozilmadi", error); // video baribir ochiladi
        return session.first;
      }
    }

    async upload(session, number, part) {
      for (let attempt = 0; !session.dead; attempt += 1) {
        try {
          const { url } = await this.request(`/recordings/${session.id}/part/`, form({ number }));
          const response = await fetch(url, { method: "PUT", body: part });
          if (response.ok) { if (this.session === session && this.state === "recording") this.onChange("recording", ""); return; }
          throw new Error(`xotira ${response.status} qaytardi`);
        } catch (error) {
          if (error.final) { session.dead = true; return; } // yozuv serverda allaqachon yopilgan
          if (this.session === session && this.state === "recording") this.onChange("recording", "yuklash kechikyapti");
          await wait(Math.min(1000 * 2 ** attempt, 15_000));
        }
      }
    }

    // Yozishni to‘xtatib, qolganini yuklaydi. `abandon()` chaqirilsa kutish to‘xtaydi, yuklangan qismi serverda qoladi.
    async finish() {
      const session = this.session;
      if (!session) { this.setState("idle"); return; }
      if (session.stopped) return session.done;
      session.stopped = true;
      this.setState("saving");
      session.done = this.save(session).catch((error) => console.error("Yozuv yakunlanmadi", error)).finally(() => {
        this.session = null;
        this.setState("idle");
      });
      return session.done;
    }

    abandon() { if (this.session) this.session.dead = true; }

    async save(session) {
      const duration = performance.now() - session.startedAt;
      const stopped = new Promise((resolve) => { session.recorder.onstop = resolve; });
      if (session.recorder.state === "inactive") session.recorder.onstop(); else session.recorder.stop();
      await stopped;
      session.clock.terminate();
      session.video.getTracks().forEach((track) => track.stop());
      session.audio.close();
      if (session.size) this.queuePart(session, false);
      else if (session.first) session.uploads = session.uploads.then(async () => this.upload(session, 1, await this.withHead(session, duration)));
      await session.uploads;
      for (let attempt = 0; !session.dead && attempt < 4; attempt += 1) {
        try {
          await this.request(`/recordings/${session.id}/finish/`, form({ duration: Math.round(duration / 1000) }));
          return;
        } catch (error) {
          if (error.final) return;
          await wait(1000 * 2 ** attempt);
        }
      }
    }
  }

  window.LiveRecorder = LiveRecorder;
})();

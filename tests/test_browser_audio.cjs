"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const root = path.join(__dirname, "..");
const workletCode = fs.readFileSync(path.join(root, "browser_audio", "capture-worklet.js"), "utf8");
const captureCode = fs.readFileSync(path.join(root, "browser_audio", "capture.js"), "utf8");

function worklet(rate) {
  const packets = [];
  let Processor;
  class AudioWorkletProcessor {
    constructor() {
      this.port = { postMessage: (buffer) => packets.push(Buffer.from(buffer)), onmessage: null };
    }
  }
  vm.runInNewContext(workletCode, {
    AudioWorkletProcessor,
    sampleRate: rate,
    ArrayBuffer,
    DataView,
    Float64Array,
    registerProcessor: (name, implementation) => {
      assert.equal(name, "yumemita-audio");
      Processor = implementation;
    },
  });
  return {
    processor: new Processor({ processorOptions: { sampleRate: 16000, chunkSize: 512 } }),
    packets,
  };
}

function feed(harness, samples, blockSizes) {
  let offset = 0;
  let block = 0;
  while (offset < samples[0].length) {
    const size = Math.min(blockSizes[block++ % blockSizes.length], samples[0].length - offset);
    const output = new Float32Array(size).fill(1);
    harness.processor.process(
      [samples.map((channel) => channel.subarray(offset, offset + size))],
      [[output]],
    );
    assert.ok(
      output.every((value) => value === 0),
      "the processor must never play captured audio",
    );
    offset += size;
  }
}

for (const rate of [8000, 16000, 22050, 44100, 48000, 96000]) {
  test(`continuous ${rate} Hz resampling is independent of render-block boundaries`, () => {
    const count = rate + 97;
    const left = Float32Array.from(
      { length: count },
      (_, index) => 0.6 * Math.sin((2 * Math.PI * 1000 * index) / rate),
    );
    const right = Float32Array.from(left, (value) => value * 0.5);
    const regular = worklet(rate);
    const uneven = worklet(rate);
    feed(regular, [left, right], [128]);
    feed(uneven, [left, right], [1, 31, 127, 512, 13, 99]);
    const expectedSamples = Math.floor(((count - 1) * 16000) / rate) + 1;
    assert.equal(regular.packets.length, Math.floor(expectedSamples / 512));
    assert.equal(regular.processor._chunkOffset, expectedSamples % 512);
    assert.deepEqual(
      regular.packets,
      uneven.packets,
      "no samples may disappear or duplicate at block boundaries",
    );
    for (const packet of regular.packets) {
      assert.equal(packet.length, 2048);
      for (let offset = 0; offset < packet.length; offset += 4) {
        const value = packet.readFloatLE(offset);
        assert.ok(Number.isFinite(value) && Math.abs(value) <= 1);
      }
    }
  });
}

test("PCM is little-endian, sanitizes invalid input, mixes stereo, and stops cleanly", () => {
  const harness = worklet(16000);
  const values = new Float32Array(512).fill(0.5);
  feed(harness, [values], [128]);
  assert.deepEqual([...harness.packets[0].subarray(0, 4)], [0, 0, 0, 63]);
  const bad = new Float32Array(512).fill(NaN);
  const opposite = new Float32Array(512).fill(Infinity);
  feed(harness, [bad, opposite], [128]);
  assert.ok(harness.packets[1].every((byte) => byte === 0));
  const positive = new Float32Array(512).fill(1);
  const negative = new Float32Array(512).fill(-1);
  feed(harness, [positive, negative], [128]);
  assert.ok(harness.packets[2].every((byte) => byte === 0));
  harness.processor.port.onmessage({ data: { type: "stop" } });
  assert.equal(harness.processor.process([[values]], [[new Float32Array(128)]]), false);
  assert.equal(harness.packets.length, 3);
});

test("downsampling suppresses high-frequency sound that would alias into speech", () => {
  const rms = (frequency) => {
    const harness = worklet(48000);
    const samples = Float32Array.from(
      { length: 48000 },
      (_, index) => 0.8 * Math.sin((2 * Math.PI * frequency * index) / 48000),
    );
    feed(harness, [samples], [128]);
    const bytes = Buffer.concat(harness.packets).subarray(2048);
    let sum = 0;
    for (let index = 0; index < bytes.length; index += 4) sum += bytes.readFloatLE(index) ** 2;
    return Math.sqrt(sum / (bytes.length / 4));
  };
  assert.ok(rms(1000) > 0.5);
  assert.ok(rms(12000) < 0.03);
});

function browser({ surface = "browser", audio = true, pick, autoOpen = true, messages } = {}) {
  const elements = new Map();
  const tracks = [];
  const contexts = [];
  const sockets = [];
  const processors = [];
  const requested = [];
  const listeners = {};
  class Element {
    constructor() {
      this.dataset = {};
      this.events = {};
      this.textContent = "";
      this.disabled = false;
      this.hidden = false;
    }
    addEventListener(name, callback) {
      this.events[name] = callback;
    }
    click() {
      return this.events.click();
    }
  }
  class Track {
    constructor(kind) {
      this.kind = kind;
      this.readyState = "live";
      this.label = kind === "video" ? "示例视频页面" : "标签页音频";
      this.events = {};
      this.stops = 0;
      tracks.push(this);
    }
    getSettings() {
      return { displaySurface: surface };
    }
    addEventListener(name, callback) {
      this.events[name] = callback;
    }
    stop() {
      this.readyState = "ended";
      this.stops += 1;
    }
    end() {
      this.readyState = "ended";
      this.events.ended();
    }
  }
  class MediaStream {
    constructor(values) {
      this.values = values;
    }
    getTracks() {
      return this.values;
    }
    getAudioTracks() {
      return this.values.filter((track) => track.kind === "audio");
    }
    getVideoTracks() {
      return this.values.filter((track) => track.kind === "video");
    }
  }
  const stream = new MediaStream([new Track("video"), ...(audio ? [new Track("audio")] : [])]);
  class AudioNode {
    constructor() {
      this.connections = [];
      this.disconnects = 0;
    }
    connect(node) {
      this.connections.push(node);
      return node;
    }
    disconnect() {
      this.disconnects += 1;
    }
  }
  class AudioContext {
    constructor() {
      this.state = "running";
      this.modules = [];
      this.destination = {};
      this.audioWorklet = { addModule: async (url) => this.modules.push(url) };
      contexts.push(this);
    }
    resume() {
      return Promise.resolve();
    }
    close() {
      this.state = "closed";
      return Promise.resolve();
    }
    createMediaStreamSource(value) {
      this.source = new AudioNode();
      this.source.stream = value;
      return this.source;
    }
    createGain() {
      this.gain = new AudioNode();
      this.gain.gain = { value: 1 };
      return this.gain;
    }
  }
  class AudioWorkletNode extends AudioNode {
    constructor(context, name, options) {
      super();
      this.name = name;
      this.options = options;
      this.port = {
        onmessage: null,
        postMessage: (value) => {
          this.command = value;
        },
        close: () => {
          this.port.closed = true;
        },
      };
      processors.push(this);
    }
  }
  class WebSocket {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSED = 3;
    constructor(url) {
      this.url = url;
      this.sent = [];
      this.bufferedAmount = 0;
      this.readyState = 0;
      sockets.push(this);
      if (autoOpen) queueMicrotask(() => this.open());
    }
    open() {
      this.readyState = 1;
      if (this.onopen) this.onopen();
    }
    send(value) {
      assert.equal(this.readyState, 1);
      this.sent.push(value);
    }
    close() {
      this.readyState = 3;
    }
    remoteClose() {
      this.readyState = 3;
      if (this.onclose) this.onclose();
    }
  }
  const window = {
    YUMEMITA_AUDIO: {
      websocketUrl: "ws://127.0.0.1:50000/?token=local-test",
      sampleRate: 16000,
      chunkSize: 512,
      messages,
    },
    AudioContext,
    AudioWorkletNode,
    addEventListener: (name, callback) => {
      listeners[name] = callback;
    },
  };
  const navigator = {
    mediaDevices: {
      getDisplayMedia: (options) => {
        requested.push(options);
        return pick ? pick(stream) : Promise.resolve(stream);
      },
      getUserMedia: () => {
        throw new Error("must never fall back to system/microphone audio");
      },
    },
  };
  const document = {
    title: "YumeMitaTranslate 单页音频",
    getElementById: (id) => {
      if (!elements.has(id)) elements.set(id, new Element());
      return elements.get(id);
    },
  };
  vm.runInNewContext(captureCode, {
    window,
    document,
    navigator,
    AudioContext,
    AudioWorkletNode,
    MediaStream,
    WebSocket,
    URL,
    ArrayBuffer,
    setTimeout,
    clearTimeout,
  });
  return {
    elements,
    tracks,
    contexts,
    sockets,
    processors,
    requested,
    listeners,
    stream,
    window,
    choose: () => elements.get("choose-button").click(),
    stop: () => elements.get("stop-button").click(),
  };
}

test("selected-tab capture sends start then PCM, never connects video or plays audio, and fully stops", async () => {
  const page = browser();
  await page.choose();
  const {
    sockets: [socket],
    contexts: [context],
    processors: [processor],
  } = page;
  assert.equal(page.elements.get("status-badge").dataset.state, "active");
  assert.deepEqual(JSON.parse(JSON.stringify(page.requested[0])), {
    video: true,
    audio: { suppressLocalAudioPlayback: false },
    systemAudio: "exclude",
    selfBrowserSurface: "exclude",
    surfaceSwitching: "exclude",
  });
  assert.deepEqual(
    context.source.stream.getTracks().map((track) => track.kind),
    ["audio"],
  );
  assert.equal(context.gain.gain.value, 0);
  assert.equal(context.source.connections[0], processor);
  assert.equal(processor.connections[0], context.gain);
  assert.equal(context.gain.connections[0], context.destination);
  assert.equal(socket.sent[0], "start");
  const pcm = new ArrayBuffer(2048);
  processor.port.onmessage({ data: pcm });
  assert.equal(socket.sent[1], pcm);
  page.stop();
  assert.equal(socket.sent[2], "stop");
  assert.equal(socket.readyState, 3);
  assert.equal(context.state, "closed");
  assert.ok(page.tracks.every((track) => track.stops === 1));
  assert.ok(processor.port.closed);
  assert.equal(page.elements.get("stop-button").disabled, true);
});

for (const options of [
  { audio: false },
  { surface: "monitor" },
  { surface: "window" },
  { surface: undefined },
]) {
  test(`rejects missing audio or a non-tab surface: ${JSON.stringify(options)}`, async () => {
    // Destructuring defaults would otherwise turn an unknown surface into browser.
    const page = browser(
      options.surface === undefined && options.audio !== false ? { surface: null } : options,
    );
    await page.choose();
    assert.equal(page.sockets.length, 0);
    assert.ok(page.tracks.every((track) => track.stops === 1));
    assert.equal(page.contexts[0].state, "closed");
    assert.equal(page.elements.get("status-badge").dataset.state, "error");
    assert.match(page.elements.get("error-message").textContent, /标签页/);
  });
}

test("browser stop-sharing and websocket disconnect both release every track", async () => {
  for (const ended of ["track", "socket"]) {
    const page = browser();
    await page.choose();
    if (ended === "track") page.tracks[0].end();
    else page.sockets[0].remoteClose();
    assert.ok(page.tracks.every((track) => track.stops === 1));
    assert.equal(page.contexts[0].state, "closed");
    await page.choose();
    assert.equal(
      page.elements.get("status-badge").dataset.state,
      "error",
      "ended tracks cannot be reused",
    );
  }
});

test("stopping an unresolved picker releases its eventual stream and does not reconnect", async () => {
  let complete;
  const page = browser({
    pick: (stream) =>
      new Promise((resolve) => {
        complete = () => resolve(stream);
      }),
  });
  const pending = page.choose();
  page.stop();
  complete();
  await pending;
  assert.equal(page.sockets.length, 0);
  assert.ok(page.tracks.every((track) => track.stops === 1));
  assert.equal(page.contexts[0].state, "closed");
});

test("backpressure skips delayed packets without building an unbounded audio queue", async () => {
  const page = browser();
  await page.choose();
  const socket = page.sockets[0];
  const processor = page.processors[0];
  socket.bufferedAmount = 16385;
  processor.port.onmessage({ data: new ArrayBuffer(2048) });
  assert.equal(socket.sent.length, 1);
  assert.equal(page.elements.get("status-badge").dataset.state, "active");
  socket.bufferedAmount = 0;
  processor.port.onmessage({ data: new ArrayBuffer(2048) });
  assert.equal(socket.sent.length, 2);
  page.listeners.pagehide();
  assert.ok(page.tracks.every((track) => track.stops === 1));
  assert.equal(page.contexts[0].state, "closed");
});

test("capture page uses only local assets and has no video-reading or alternate audio fallback", () => {
  const html = fs.readFileSync(path.join(root, "browser_audio", "index.html"), "utf8");
  assert.match(html, /src="\/capture\.js"/);
  assert.doesNotMatch(html, /<(video|canvas)\b|https?:\/\//i);
  assert.doesNotMatch(
    captureCode,
    /getUserMedia|getImageData|drawImage|ImageCapture|MediaRecorder|createVideo/,
  );
});

test("the capture page localizes both idle and active states", async () => {
  const catalog = JSON.parse(
    fs.readFileSync(path.join(root, "browser_audio", "capture_strings.json"), "utf8"),
  );
  const messages = Object.fromEntries(
    Object.entries(catalog).map(([source, texts]) => [source, texts.ja]),
  );
  const page = browser({ messages });
  assert.equal(page.elements.get("choose-button").textContent, "動画のタブを選択");
  await page.choose();
  assert.equal(page.elements.get("status-label").textContent, "共有中");
});

/* Capture only the audio of an explicitly chosen browser tab. */
(() => {
  "use strict";

  const tr = (message) => window.YUMEMITA_AUDIO?.messages?.[message] ?? message;
  const byId = (id) => document.getElementById(id);
  const ui = {
    choose: byId("choose-button"),
    stop: byId("stop-button"),
    badge: byId("status-badge"),
    label: byId("status-label"),
    title: byId("status-title"),
    detail: byId("status-detail"),
    source: byId("source-name"),
    connection: byId("connection-state"),
    error: byId("error-message"),
  };
  let current = null;
  let serial = 0;

  class CaptureError extends Error {}
  const isCurrent = (session) => current === session && !session.disposed;

  function setState(state, title, detail, error = "") {
    ui.badge.dataset.state = state;
    ui.label.textContent = {
      idle: tr("待选择"),
      choosing: tr("等待选择"),
      connecting: tr("正在连接"),
      active: tr("正在共享"),
      stopped: tr("已停止"),
      error: tr("连接未完成"),
    }[state];
    ui.title.textContent = title;
    ui.detail.textContent = detail;
    ui.error.textContent = error;
    ui.error.hidden = !error;
    ui.choose.disabled = state === "choosing";
    ui.choose.textContent = state === "idle" ? tr("选择视频页面") : tr("重新选择页面");
    ui.stop.disabled = !current;
    ui.connection.textContent =
      state === "active"
        ? tr("已连接 · 仅此标签页")
        : state === "connecting"
          ? tr("正在连接本机")
          : tr("未连接");
  }

  function dispose(session) {
    if (!session || session.disposed) return;
    session.disposed = true;
    if (session.cancelOpen) session.cancelOpen();
    if (session.node) {
      session.node.port.onmessage = null;
      try {
        session.node.port.postMessage({ type: "stop" });
      } catch (_) {}
      try {
        session.node.port.close();
      } catch (_) {}
      session.node.onprocessorerror = null;
    }
    for (const node of [session.source, session.node, session.silencer]) {
      if (node)
        try {
          node.disconnect();
        } catch (_) {}
    }
    if (session.stream) for (const track of session.stream.getTracks()) track.stop();
    if (session.context && session.context.state !== "closed") {
      session.context.close().catch(() => {});
    }
    if (session.socket) {
      const socket = session.socket;
      socket.onopen = socket.onclose = socket.onerror = socket.onmessage = null;
      try {
        if (socket.readyState === WebSocket.OPEN && session.started) socket.send("stop");
        if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
          socket.close(1000, "capture stopped");
      } catch (_) {}
    }
  }

  function finish(session, title, detail, error = "") {
    if (!isCurrent(session)) return;
    current = null;
    serial += 1;
    dispose(session);
    ui.source.textContent = tr("尚未选择");
    setState(error ? "error" : "stopped", title, detail, error);
  }

  function readConfig() {
    const config = window.YUMEMITA_AUDIO;
    if (!config || config.sampleRate !== 16000 || config.chunkSize !== 512) {
      throw new CaptureError(tr("连接信息缺失，请从 YumeMitaTranslate 设置中重新打开此页面。"));
    }
    let url;
    try {
      url = new URL(config.websocketUrl);
    } catch (_) {
      throw new CaptureError(tr("本机连接地址无效，请从 YumeMitaTranslate 重新打开此页面。"));
    }
    if (url.protocol !== "ws:" || !["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)) {
      throw new CaptureError(tr("音频只能连接到本机 YumeMitaTranslate，请重新打开音频共享页面。"));
    }
    return config;
  }

  function openSocket(session, url) {
    return new Promise((resolve, reject) => {
      const socket = new WebSocket(url);
      session.socket = socket;
      let pending = true;
      const timer = setTimeout(
        () =>
          fail(
            new CaptureError(tr("连接本机超时，请确认 YumeMitaTranslate 正在运行后重新选择页面。")),
          ),
        10000,
      );
      function fail(error) {
        if (!pending) return;
        pending = false;
        clearTimeout(timer);
        session.cancelOpen = null;
        reject(error);
      }
      session.cancelOpen = () => fail(new CaptureError(tr("音频共享已停止。")));
      socket.onopen = () => {
        if (!pending) return;
        pending = false;
        clearTimeout(timer);
        session.cancelOpen = null;
        resolve(socket);
      };
      socket.onerror = () => {
        const error = new CaptureError(
          tr("无法连接本机 YumeMitaTranslate，请检查应用仍在运行，再重新选择页面。"),
        );
        if (pending) fail(error);
        else
          finish(
            session,
            tr("本机连接中断"),
            tr("音频采集已停止，可重新选择页面。"),
            error.message,
          );
      };
      socket.onclose = () => {
        const error = new CaptureError(tr("本机连接已断开，音频采集已停止。"));
        if (pending) fail(error);
        else
          finish(
            session,
            tr("本机连接已断开"),
            tr("回到 YumeMitaTranslate 检查音频模式，然后重新选择页面。"),
            error.message,
          );
      };
      socket.onmessage = (event) => {
        if (typeof event.data !== "string") return;
        try {
          const message = JSON.parse(event.data);
          if (message.type === "error")
            finish(
              session,
              tr("本机连接未完成"),
              tr("音频采集已停止，请重新选择页面。"),
              String(message.message || tr("YumeMitaTranslate 无法接收此音频。")),
            );
        } catch (_) {}
      };
    });
  }

  function describeError(error) {
    if (error instanceof CaptureError) return error.message;
    if (error && error.name === "NotAllowedError")
      return tr("未获得标签页音频权限。请重新选择 Chrome / Edge 标签页，并勾选分享标签页音频。");
    if (error && error.name === "NotFoundError")
      return tr("没有找到可共享的标签页，请先打开视频页面，再重新选择。");
    if (error && error.name === "NotReadableError")
      return tr("无法读取所选页面的声音，请重新选择标签页，并勾选分享标签页音频。");
    return tr("未能开始音频共享。请使用桌面版 Chrome 或 Edge，重新选择标签页并分享音频。");
  }

  async function choosePage() {
    let config;
    try {
      config = readConfig();
      if (
        !navigator.mediaDevices ||
        typeof navigator.mediaDevices.getDisplayMedia !== "function" ||
        !window.AudioContext ||
        !window.AudioWorkletNode
      ) {
        throw new CaptureError(
          tr(
            "此浏览器不支持标签页音频采集，请使用桌面版 Chrome 或 Edge，并从 YumeMitaTranslate 打开此页面。",
          ),
        );
      }
    } catch (error) {
      setState(
        "error",
        tr("暂时无法开始"),
        tr("请检查浏览器与 YumeMitaTranslate。"),
        describeError(error),
      );
      return;
    }

    const previous = current;
    const session = { id: ++serial, disposed: false, started: false };
    current = session;
    dispose(previous);
    ui.source.textContent = tr("等待选择标签页");
    setState(
      "choosing",
      tr("请选择视频所在的标签页"),
      tr("在浏览器弹窗中选择 Chrome / Edge 标签页，并勾选分享标签页音频。"),
    );

    try {
      // These calls occur directly in the user's click handler. Do not put an
      // awaited cleanup or network request before the display-media picker.
      session.context = new AudioContext({ latencyHint: "interactive" });
      const resumed = session.context.resume();
      resumed.catch(() => {});
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: true,
        audio: { suppressLocalAudioPlayback: false },
        systemAudio: "exclude",
        selfBrowserSurface: "exclude",
        surfaceSwitching: "exclude",
      });
      if (!isCurrent(session)) {
        for (const track of stream.getTracks()) track.stop();
        return;
      }
      session.stream = stream;
      const audioTracks = stream.getAudioTracks();
      if (!audioTracks.length)
        throw new CaptureError(
          tr(
            "没有收到标签页音频。请重新选择 Chrome / Edge 标签页，并勾选分享标签页音频；不要选择整个屏幕或窗口。",
          ),
        );
      const videoTracks = stream.getVideoTracks();
      const surface = videoTracks[0] && videoTracks[0].getSettings().displaySurface;
      if (surface !== "browser")
        throw new CaptureError(
          tr(
            "仅支持浏览器标签页。请使用桌面版 Chrome / Edge，重新选择标签页并分享音频，不要选择整个屏幕或窗口。",
          ),
        );
      if (stream.getTracks().some((track) => track.readyState === "ended"))
        throw new CaptureError(tr("所选标签页已停止共享，请重新选择页面并分享音频。"));
      for (const track of stream.getTracks())
        track.addEventListener(
          "ended",
          () => finish(session, tr("浏览器共享已结束"), tr("音频采集已停止，可重新选择页面。")),
          { once: true },
        );
      const sourceTitle = (
        videoTracks[0].label ||
        audioTracks[0].label ||
        tr("浏览器标签页")
      ).slice(0, 256);
      ui.source.textContent = sourceTitle;
      setState(
        "connecting",
        tr("正在连接本机 YumeMitaTranslate"),
        tr("页面会保持原来的播放声音，本页不会重复播放。此连接只传输音频。"),
      );
      await resumed;
      if (!isCurrent(session)) return;
      if (!session.context.audioWorklet)
        throw new CaptureError(
          tr("浏览器未启用音频处理功能，请使用桌面版 Chrome 或 Edge 重新打开此页面。"),
        );
      await session.context.audioWorklet.addModule("/capture-worklet.js");
      if (!isCurrent(session)) return;
      const socket = await openSocket(session, config.websocketUrl);
      if (!isCurrent(session)) return;
      session.node = new AudioWorkletNode(session.context, "yumemita-audio", {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [1],
        processorOptions: { sampleRate: config.sampleRate, chunkSize: config.chunkSize },
      });
      session.node.onprocessorerror = () =>
        finish(
          session,
          tr("音频处理已停止"),
          tr("可重新选择页面。"),
          tr("音频处理发生错误，已停止本次共享。"),
        );
      session.node.port.onmessage = (event) => {
        if (!isCurrent(session) || !session.started) return;
        const buffer = event.data;
        if (!(buffer instanceof ArrayBuffer) || buffer.byteLength !== config.chunkSize * 4) {
          finish(
            session,
            tr("音频格式异常"),
            tr("可重新选择页面。"),
            tr("没有收到有效的音频数据，已停止共享。"),
          );
          return;
        }
        if (socket.readyState !== WebSocket.OPEN) {
          finish(session, tr("本机连接已断开"), tr("音频采集已停止，可重新选择页面。"));
          return;
        }
        if (socket.bufferedAmount > 16384) {
          session.skipping = true;
          ui.detail.textContent = tr("本机处理暂时较慢，已跳过延迟音频以保持实时。");
          return;
        }
        if (session.skipping) {
          session.skipping = false;
          ui.detail.textContent = tr(
            "连接已恢复，正在接收标签页声音。在 YumeMitaTranslate 中查看转写与翻译。",
          );
        }
        try {
          socket.send(buffer);
        } catch (_) {
          finish(session, tr("本机连接已断开"), tr("音频采集已停止，可重新选择页面。"));
        }
      };
      // Only audio tracks enter the graph. Video frames are never accessed or
      // attached to a video/canvas element, and no video data is transmitted.
      const audioStream = new MediaStream(audioTracks);
      session.source = session.context.createMediaStreamSource(audioStream);
      session.silencer = session.context.createGain();
      session.silencer.gain.value = 0;
      socket.send("start");
      session.started = true;
      session.source.connect(session.node);
      session.node.connect(session.silencer);
      session.silencer.connect(session.context.destination);
      setState(
        "active",
        tr("正在接收这个标签页的声音"),
        tr("请保持原页面播放，在 YumeMitaTranslate 窗口查看实时转写与翻译。"),
      );
    } catch (error) {
      if (isCurrent(session))
        finish(session, tr("没有开始音频共享"), tr("请重新选择视频标签页。"), describeError(error));
    }
  }

  ui.choose.addEventListener("click", choosePage);
  ui.stop.addEventListener("click", () => {
    if (current) finish(current, tr("已停止音频共享"), tr("重新选择页面即可继续翻译。"));
  });
  window.addEventListener("pagehide", () => {
    const session = current;
    current = null;
    serial += 1;
    dispose(session);
  });
  setState("idle", tr("选择正在播放的视频或直播"), tr("此页面只接收你选中的标签页音频。"));
})();

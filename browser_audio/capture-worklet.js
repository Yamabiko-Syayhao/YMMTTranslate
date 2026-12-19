/* Continuous mono PCM resampling. No audio is played by this processor. */
class YumeMitaAudioProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const settings = options.processorOptions || {};
    this._targetRate = settings.sampleRate || 16000;
    this._chunkSize = settings.chunkSize || 512;
    if (this._targetRate !== 16000 || this._chunkSize !== 512) {
      throw new Error("Unsupported audio format");
    }
    this._sourceRate = sampleRate;
    this._inputIndex = -1;
    this._nextOutputNumerator = 0;
    this._previous = 0;
    this._chunk = new ArrayBuffer(this._chunkSize * 4);
    this._view = new DataView(this._chunk);
    this._chunkOffset = 0;
    this._stopped = false;

    // A short windowed-sinc low-pass filter avoids folding music and other
    // high-frequency sound into the speech band when reducing the sample rate.
    this._filter = null;
    if (this._sourceRate > this._targetRate) {
      const taps = Math.min(
        127,
        Math.max(31, 2 * Math.ceil((8 * this._sourceRate) / this._targetRate) + 1),
      );
      const cutoff = (0.45 * this._targetRate) / this._sourceRate;
      const middle = (taps - 1) / 2;
      this._filter = new Float64Array(taps);
      this._history = new Float64Array(taps);
      this._historyOffset = 0;
      let sum = 0;
      for (let index = 0; index < taps; index += 1) {
        const distance = index - middle;
        const sinc =
          distance === 0
            ? 2 * cutoff
            : Math.sin(2 * Math.PI * cutoff * distance) / (Math.PI * distance);
        this._filter[index] = sinc * (0.5 - 0.5 * Math.cos((2 * Math.PI * index) / (taps - 1)));
        sum += this._filter[index];
      }
      for (let index = 0; index < taps; index += 1) this._filter[index] /= sum;
    }
    this.port.onmessage = (event) => {
      if (event.data && event.data.type === "stop") this._stopped = true;
    };
  }

  _filterSample(value) {
    if (!this._filter) return value;
    this._history[this._historyOffset] = value;
    let filtered = 0;
    let pointer = this._historyOffset;
    for (let index = 0; index < this._filter.length; index += 1) {
      filtered += this._filter[index] * this._history[pointer];
      pointer = pointer === 0 ? this._history.length - 1 : pointer - 1;
    }
    this._historyOffset = (this._historyOffset + 1) % this._history.length;
    return filtered;
  }

  _append(value) {
    value = Number.isFinite(value) ? Math.max(-1, Math.min(1, value)) : 0;
    this._view.setFloat32(this._chunkOffset * 4, value, true);
    this._chunkOffset += 1;
    if (this._chunkOffset === this._chunkSize) {
      this.port.postMessage(this._chunk, [this._chunk]);
      this._chunk = new ArrayBuffer(this._chunkSize * 4);
      this._view = new DataView(this._chunk);
      this._chunkOffset = 0;
    }
  }

  process(inputs, outputs) {
    for (const output of outputs) for (const channel of output) channel.fill(0);
    if (this._stopped) return false;
    const channels = inputs[0];
    if (!channels || !channels.length || !channels[0].length) return true;
    for (let index = 0; index < channels[0].length; index += 1) {
      let value = 0;
      for (const channel of channels) {
        const sample = channel[index];
        value += Number.isFinite(sample) ? Math.max(-1, Math.min(1, sample)) : 0;
      }
      value = this._filterSample(value / channels.length);
      this._inputIndex += 1;
      if (this._inputIndex === 0) {
        this._append(value);
        this._nextOutputNumerator = this._sourceRate;
      } else {
        // Integer-rate phase is preserved between process() calls. The previous
        // input sample supplies interpolation across every render-block boundary.
        const end = this._inputIndex * this._targetRate;
        const start = end - this._targetRate;
        while (this._nextOutputNumerator <= end) {
          const fraction = (this._nextOutputNumerator - start) / this._targetRate;
          this._append(this._previous + (value - this._previous) * fraction);
          this._nextOutputNumerator += this._sourceRate;
        }
      }
      this._previous = value;
    }
    return true;
  }
}

registerProcessor("yumemita-audio", YumeMitaAudioProcessor);

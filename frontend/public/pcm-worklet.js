/*
 * Dictation audio: converts the microphone stream to 16 kHz mono 16-bit PCM in ~100 ms frames for the
 * offline speech recogniser on the server, and reports the input level for the on-screen meter.
 */
class PcmWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.pos = 0;           // fractional read position for resampling
    this.carry = new Float32Array(0);
    this.frame = new Int16Array(1600);
    this.fill = 0;
    this.peak = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input.length || !input[0].length) return true;
    // mix down to mono
    const n = input[0].length;
    const mono = new Float32Array(this.carry.length + n);
    mono.set(this.carry);
    for (let c = 0; c < input.length; c += 1) {
      const ch = input[c];
      for (let i = 0; i < n; i += 1) mono[this.carry.length + i] += ch[i] / input.length;
    }
    // linear-interpolation resample with a small averaging window against aliasing
    let pos = this.pos;
    const ratio = this.ratio;
    while (pos + ratio < mono.length) {
      const start = Math.floor(pos);
      const end = Math.min(mono.length, Math.floor(pos + ratio));
      let sum = 0;
      for (let i = start; i < end; i += 1) sum += mono[i];
      const v = end > start ? sum / (end - start) : mono[start];
      const s = Math.max(-1, Math.min(1, v));
      this.peak = Math.max(this.peak, Math.abs(s));
      this.frame[this.fill] = s < 0 ? s * 0x8000 : s * 0x7fff;
      this.fill += 1;
      if (this.fill === this.frame.length) {
        this.port.postMessage({ pcm: this.frame.buffer, level: this.peak }, [this.frame.buffer]);
        this.frame = new Int16Array(1600);
        this.fill = 0;
        this.peak = 0;
      }
      pos += ratio;
    }
    const keep = Math.floor(pos);
    this.carry = mono.slice(keep);
    this.pos = pos - keep;
    return true;
  }
}

registerProcessor("pcm-worklet", PcmWorklet);

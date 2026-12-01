class PCM16Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunk = new Int16Array(320); // 20 ms at 16 kHz mono.
    this.offset = 0;
    this.speaking = false;
    this.speechFrames = 0;
    this.silenceFrames = 0;
    this.preRoll = [];
  }

  _emitSample(int16Sample) {
    this.chunk[this.offset++] = int16Sample;
    if (this.offset === this.chunk.length) {
      const completed = this.chunk;
      this.chunk = new Int16Array(320);
      this.offset = 0;
      this.port.postMessage(completed.buffer, [completed.buffer]);
    }
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    const output = outputs[0]?.[0];
    if (output) output.fill(0);
    if (!input) return true;

    let energy = 0;
    for (const sample of input) energy += sample * sample;
    const rms = Math.sqrt(energy / input.length);
    // Require ~120ms of sustained speech before opening the mic gate so brief taps/door/gate
    // noises never reach Gemini Live's server-side VAD or trigger client barge-in.
    const onsetFrames = 15;
    const quietFrames = Math.round(sampleRate * 1.1 / input.length);

    if (!this.speaking) {
      this.preRoll.push(new Float32Array(input));
      if (this.preRoll.length > onsetFrames) {
        this.preRoll.shift();
      }
      if (rms > 0.022) {
        this.speechFrames += 1;
        if (this.speechFrames >= onsetFrames) {
          this.speaking = true;
          this.speechFrames = 0;
          this.silenceFrames = 0;
          this.port.postMessage({ type: "speech_start" });
          for (const frame of this.preRoll) {
            for (const sample of frame) {
              const clipped = Math.max(-1, Math.min(1, sample));
              this._emitSample(clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff);
            }
          }
          this.preRoll = [];
          return true;
        }
      } else {
        this.speechFrames = 0;
      }
      // Send silence while gated so transient noises cannot interrupt Gemini Live.
      for (let i = 0; i < input.length; i++) {
        this._emitSample(0);
      }
      return true;
    }

    this.silenceFrames = rms < 0.012 ? this.silenceFrames + 1 : 0;
    if (this.silenceFrames >= quietFrames) {
      this.speaking = false;
      this.speechFrames = 0;
      this.silenceFrames = 0;
      this.preRoll = [];
      this.port.postMessage({ type: "speech_end" });
    }

    for (const sample of input) {
      const clipped = Math.max(-1, Math.min(1, sample));
      this._emitSample(clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff);
    }
    return true;
  }
}

registerProcessor("pcm16-capture", PCM16Capture);

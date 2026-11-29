class PCM16Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunk = new Int16Array(320); // 20 ms at 16 kHz mono.
    this.offset = 0;
    this.speaking = false;
    this.silenceFrames = 0;
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    const output = outputs[0]?.[0];
    if (output) output.fill(0);
    if (!input) return true;

    let energy = 0;
    for (const sample of input) energy += sample * sample;
    const rms = Math.sqrt(energy / input.length);
    const quietFrames = Math.round(sampleRate * 0.65 / input.length);
    if (!this.speaking && rms > 0.02) {
      this.speaking = true;
      this.silenceFrames = 0;
      this.port.postMessage({ type: "speech_start" });
    } else if (this.speaking) {
      this.silenceFrames = rms < 0.012 ? this.silenceFrames + 1 : 0;
      if (this.silenceFrames >= quietFrames) {
        this.speaking = false;
        this.silenceFrames = 0;
        this.port.postMessage({ type: "speech_end" });
      }
    }

    for (const sample of input) {
      const clipped = Math.max(-1, Math.min(1, sample));
      this.chunk[this.offset++] = clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff;
      if (this.offset === this.chunk.length) {
        const completed = this.chunk;
        this.chunk = new Int16Array(320);
        this.offset = 0;
        this.port.postMessage(completed.buffer, [completed.buffer]);
      }
    }
    return true;
  }
}

registerProcessor("pcm16-capture", PCM16Capture);

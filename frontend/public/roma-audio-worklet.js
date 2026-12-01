/* ROMA live microphone encoder: 16 kHz mono PCM16, 20 ms frames. */
class RomaPcm16CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.sourcePosition = 0;
    this.targetSampleRate = 16000;
    this.frameSamples = 320;
    this.pending = new Int16Array(this.frameSamples);
    this.pendingLength = 0;
  }

  process(inputs, outputs) {
    const input = inputs?.[0]?.[0];
    const output = outputs?.[0]?.[0];
    if (output) output.fill(0);
    if (!input) return true;

    const ratio = sampleRate / this.targetSampleRate;
    let position = this.sourcePosition;
    while (position < input.length) {
      const left = Math.min(Math.floor(position), input.length - 1);
      const right = Math.min(left + 1, input.length - 1);
      const fraction = position - left;
      const sample = Math.max(-1, Math.min(1, input[left] * (1 - fraction) + input[right] * fraction));
      this.pending[this.pendingLength] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
      this.pendingLength += 1;
      position += ratio;

      if (this.pendingLength === this.frameSamples) {
        const frame = this.pending;
        this.pending = new Int16Array(this.frameSamples);
        this.pendingLength = 0;
        this.port.postMessage(frame.buffer, [frame.buffer]);
      }
    }
    this.sourcePosition = position - input.length;
    return true;
  }
}
registerProcessor("roma-pcm16-capture", RomaPcm16CaptureProcessor);

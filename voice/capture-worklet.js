class MicrophoneCapture extends AudioWorkletProcessor {
  constructor({processorOptions}) {
    super();
    this.remainingFrames = processorOptions.maxFrames;
    this.buffer = new Float32Array(4096);
    this.used = 0;
    this.stopped = false;
    this.port.onmessage = ({data}) => {
      if (data === 'stop') {
        this.flush();
        this.port.postMessage('stopped');
      }
      this.stopped = true;
    };
  }

  flush() {
    if (!this.used) return;
    const samples = this.buffer.subarray(0, this.used);
    this.port.postMessage(samples, [samples.buffer]);
    this.buffer = new Float32Array(4096);
    this.used = 0;
  }

  process(inputs) {
    if (this.stopped) return false;
    const samples = inputs[0][0];
    if (!samples) return true;

    const length = Math.min(samples.length, this.remainingFrames);
    for (let offset = 0; offset < length;) {
      const count = Math.min(length - offset, this.buffer.length - this.used);
      this.buffer.set(samples.subarray(offset, offset + count), this.used);
      this.used += count;
      offset += count;
      if (this.used === this.buffer.length) this.flush();
    }
    this.remainingFrames -= length;
    // Leave the output silent while keeping the microphone input connected.
    return true;
  }
}

registerProcessor('microphone-capture', MicrophoneCapture);

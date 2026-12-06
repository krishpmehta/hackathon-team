const captureModules = new WeakMap();
const wavSampleRate = 16000;

// Durations follow the audio clock even when the browser batches worklet messages.
function createPauseDetector() {
  let voiced = 0, quiet = 0, heardSpeech = false, ended = false;
  return (rms, seconds) => {
    if (ended) return false;
    if (rms >= 0.012) {
      voiced += seconds;
      quiet = 0;
      if (voiced >= 0.12) heardSpeech = true;
    } else {
      voiced = 0;
      quiet += seconds;
    }
    ended = heardSpeech && quiet >= 1.2;
    return ended;
  };
}

async function startCapture(context, stream, onActivity) {
  if (!context.audioWorklet || typeof AudioWorkletNode !== 'function') {
    throw new Error('This browser does not support microphone recording. Open the HTTPS address in an up-to-date browser.');
  }
  if (!captureModules.has(context)) {
    captureModules.set(context, context.audioWorklet.addModule('/capture-worklet.js').catch(error => {
      captureModules.delete(context);
      throw error;
    }));
  }
  await captureModules.get(context);

  const source = context.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(context, 'microphone-capture', {
    channelCount: 1,
    channelCountMode: 'explicit',
    outputChannelCount: [1],
    processorOptions: {maxFrames: Math.floor(context.sampleRate * 59)}
  });
  const chunks = [];
  let closed = false, finish, timeout, result;
  const finished = new Promise(resolve => { finish = resolve; });

  function close(error) {
    if (closed) return;
    closed = true;
    clearTimeout(timeout);
    if (error) node.port.postMessage('cancel');
    source.disconnect();
    node.disconnect();
    node.port.close();
    finish(error);
  }

  const detectPause = createPauseDetector();
  node.port.onmessage = ({data}) => {
    if (data === 'stopped') close();
    else {
      chunks.push(data);
      if (!onActivity || result || closed) return;
      const windowSize = Math.round(context.sampleRate * 0.02);
      let peak = 0, finishedTurn = false;
      for (let start = 0; start < data.length; start += windowSize) {
        const end = Math.min(start + windowSize, data.length);
        let power = 0;
        for (let i = start; i < end; i++) power += data[i] * data[i];
        const rms = Math.sqrt(power / (end - start));
        peak = Math.max(peak, rms);
        if (detectPause(rms, (end - start) / context.sampleRate)) finishedTurn = true;
      }
      onActivity(peak, finishedTurn);
    }
  };
  node.onprocessorerror = () => close(new Error('Microphone recording failed. Try again.'));
  source.connect(node);
  node.connect(context.destination);

  return {
    stop() {
      if (!result) {
        if (!closed) {
          node.port.postMessage('stop');
          timeout = setTimeout(() => close(new Error('Microphone recording was interrupted. Try again.')), 2000);
        }
        result = finished.then(error => {
          if (error) throw error;
          return captureWav(chunks, context.sampleRate);
        });
      }
      return result;
    },
    cancel() { close(new Error('Microphone recording canceled.')); }
  };
}

async function captureWav(chunks, sampleRate) {
  const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
  if (!length) throw new Error('No microphone audio was recorded. Try again.');

  let samples = new Float32Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    samples.set(chunk, offset);
    offset += chunk.length;
  }
  if (sampleRate !== wavSampleRate) {
    const frames = Math.ceil(length * wavSampleRate / sampleRate);
    const offline = new OfflineAudioContext(1, frames, wavSampleRate);
    const source = offline.createBufferSource();
    source.buffer = offline.createBuffer(1, length, sampleRate);
    source.buffer.copyToChannel(samples, 0);
    source.connect(offline.destination);
    source.start();
    samples = (await offline.startRendering()).getChannelData(0);
  }

  const out = new DataView(new ArrayBuffer(44 + samples.length * 2));
  function tag(offset, value) {
    for (const character of value) out.setUint8(offset++, character.charCodeAt(0));
  }
  tag(0, 'RIFF');
  out.setUint32(4, out.byteLength - 8, true);
  tag(8, 'WAVE');
  tag(12, 'fmt ');
  out.setUint32(16, 16, true);
  out.setUint16(20, 1, true);
  out.setUint16(22, 1, true);
  out.setUint32(24, wavSampleRate, true);
  out.setUint32(28, wavSampleRate * 2, true);
  out.setUint16(32, 2, true);
  out.setUint16(34, 16, true);
  tag(36, 'data');
  out.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const sample = Math.max(-1, Math.min(1, samples[i]));
    out.setInt16(44 + 2 * i, Math.round(sample * (sample < 0 ? 32768 : 32767)), true);
  }
  return out.buffer;
}

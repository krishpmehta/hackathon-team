const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function loadScript(file, globals) {
  const context = vm.createContext(globals);
  vm.runInContext(fs.readFileSync(path.join(__dirname, file), 'utf8'), context);
  return context;
}

test('capture flushes the last microphone samples into a mono PCM WAV', async () => {
  let Processor;
  const makePort = () => ({
    close() {},
    postMessage(data) {
      queueMicrotask(() => this.peer.onmessage?.({data}));
    }
  });
  const mainPort = makePort();
  const audioPort = makePort();
  mainPort.peer = audioPort;
  audioPort.peer = mainPort;
  loadScript('capture-worklet.js', {
    AudioWorkletProcessor: class {
      constructor() { this.port = audioPort; }
    },
    registerProcessor(name, processor) {
      assert.equal(name, 'microphone-capture');
      Processor = processor;
    }
  });
  const {startCapture} = loadScript('capture.js', {
    AudioWorkletNode: class {
      constructor(_, name, options) {
        assert.equal(name, 'microphone-capture');
        this.processor = new Processor(options);
        this.port = mainPort;
      }
      connect() {}
      disconnect() {}
    },
    setTimeout,
    clearTimeout,
  });
  const samples = new Float32Array(4099);
  samples.set([0.5, 1, -1], 4096);
  const context = {
    sampleRate: 16000,
    audioWorklet: {
      async addModule(url) { assert.equal(url, '/capture-worklet.js'); }
    },
    createMediaStreamSource() {
      return {
        connect(node) { node.processor.process([[samples]]); },
        disconnect() {}
      };
    },
    destination: {}
  };
  const capture = await startCapture(context, {});
  const wav = Buffer.from(await capture.stop());

  assert.equal(wav.toString('ascii', 0, 4), 'RIFF');
  assert.equal(wav.readUInt32LE(4), 8234);
  assert.equal(wav.toString('ascii', 8, 16), 'WAVEfmt ');
  assert.equal(wav.readUInt16LE(20), 1);
  assert.equal(wav.readUInt16LE(22), 1);
  assert.equal(wav.readUInt32LE(24), 16000);
  assert.equal(wav.readUInt16LE(34), 16);
  assert.equal(wav.toString('ascii', 36, 40), 'data');
  assert.equal(wav.readUInt32LE(40), 8198);
  assert.deepEqual([8236, 8238, 8240].map(offset => wav.readInt16LE(offset)),
    [16384, 32767, -32768]);
});

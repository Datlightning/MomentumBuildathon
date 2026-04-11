/**
 * Browser microphone → mono 16-bit PCM WAV @ 16 kHz (Whisper-friendly).
 * Uses Web Audio API (ScriptProcessorNode). HTTPS or localhost required for getUserMedia.
 *
 * Includes AnalyserNode + RMS meter for visual feedback while recording.
 */
(function (global) {
  "use strict";

  function writeString(view, offset, string) {
    for (let i = 0; i < string.length; i++) {
      view.setUint8(offset + i, string.charCodeAt(i));
    }
  }

  function floatTo16BitPCM(view, offset, input) {
    for (let i = 0; i < input.length; i++, offset += 2) {
      const s = Math.max(-1, Math.min(1, input[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
  }

  function downsampleBuffer(buffer, inputRate, outputRate) {
    if (inputRate === outputRate) return buffer;
    const ratio = inputRate / outputRate;
    const outLen = Math.round(buffer.length / ratio);
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(Math.floor((i + 1) * ratio), buffer.length);
      let sum = 0;
      for (let j = start; j < end; j++) sum += buffer[j];
      out[i] = sum / (end - start || 1);
    }
    return out;
  }

  function mergeBuffers(buffers, length) {
    const out = new Float32Array(length);
    let offset = 0;
    for (let i = 0; i < buffers.length; i++) {
      out.set(buffers[i], offset);
      offset += buffers[i].length;
    }
    return out;
  }

  function encodeWavMono16Le(samples, sampleRate) {
    const buf = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buf);
    writeString(view, 0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    writeString(view, 8, "WAVE");
    writeString(view, 12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeString(view, 36, "data");
    view.setUint32(40, samples.length * 2, true);
    floatTo16BitPCM(view, 44, samples);
    return new Blob([buf], { type: "audio/wav" });
  }

  const TARGET_RATE = 16000;

  /** RMS 0…1 from time-domain analyser data (Uint8Array 0…255 centers 128). */
  function computeLevel(timeData) {
    var sum = 0;
    for (var i = 0; i < timeData.length; i++) {
      var v = (timeData[i] - 128) / 128;
      sum += v * v;
    }
    var rms = Math.sqrt(sum / timeData.length);
    return Math.min(1, rms * 4);
  }

  function MicRecorder() {
    this._ctx = null;
    this._proc = null;
    this._analyser = null;
    this._stream = null;
    this._buffers = [];
    this._length = 0;
    this._rafId = null;
    this._levelCb = null;
    this._timeData = null;
  }

  MicRecorder.prototype.start = function () {
    var self = this;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return Promise.reject(new Error("getUserMedia is not available (use HTTPS or localhost)."));
    }
    return navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      self._stream = stream;
      self._ctx = new (window.AudioContext || window.webkitAudioContext)();
      return self._ctx.resume();
    }).then(function () {
      try {
        var source = self._ctx.createMediaStreamSource(self._stream);

        self._analyser = self._ctx.createAnalyser();
        self._analyser.fftSize = 1024;
        self._analyser.smoothingTimeConstant = 0.65;
        self._timeData = new Uint8Array(self._analyser.fftSize);

        var bufferSize = 4096;
        self._proc = self._ctx.createScriptProcessor(bufferSize, 1, 1);
        self._buffers = [];
        self._length = 0;
        self._proc.onaudioprocess = function (e) {
          var ch = e.inputBuffer.getChannelData(0);
          var copy = new Float32Array(ch.length);
          copy.set(ch);
          self._buffers.push(copy);
          self._length += copy.length;
        };

        source.connect(self._analyser);
        source.connect(self._proc);
        self._mute = self._ctx.createGain();
        self._mute.gain.value = 0;
        self._proc.connect(self._mute);
        self._mute.connect(self._ctx.destination);
      } catch (err) {
        return Promise.reject(
          new Error("Web Audio setup failed (try Chrome/Edge): " + (err && err.message ? err.message : String(err)))
        );
      }
    });
  };

  /**
   * @param {function(number): void} cb — called each frame with level 0…1
   */
  MicRecorder.prototype.startLevelMonitor = function (cb) {
    var self = this;
    this.stopLevelMonitor();
    this._levelCb = cb;
    function tick() {
      if (!self._analyser || !self._levelCb) return;
      self._analyser.getByteTimeDomainData(self._timeData);
      var level = computeLevel(self._timeData);
      self._levelCb(level);
      self._rafId = window.requestAnimationFrame(tick);
    }
    this._rafId = window.requestAnimationFrame(tick);
  };

  MicRecorder.prototype.stopLevelMonitor = function () {
    if (this._rafId != null) {
      window.cancelAnimationFrame(this._rafId);
      this._rafId = null;
    }
    this._levelCb = null;
  };

  MicRecorder.prototype.stop = function () {
    this.stopLevelMonitor();
    if (this._mute) {
      try {
        this._mute.disconnect();
      } catch (_) {}
      this._mute = null;
    }
    if (this._proc) {
      try {
        this._proc.disconnect();
      } catch (_) {}
      this._proc = null;
    }
    if (this._analyser) {
      try {
        this._analyser.disconnect();
      } catch (_) {}
      this._analyser = null;
    }
    if (this._stream) {
      this._stream.getTracks().forEach(function (t) {
        t.stop();
      });
      this._stream = null;
    }
    if (this._ctx) {
      return this._ctx.close().catch(function () {});
    }
    return Promise.resolve();
  };

  MicRecorder.prototype.getWavBlob = function () {
    var merged = mergeBuffers(this._buffers, this._length);
    var inRate = this._ctx ? this._ctx.sampleRate : 48000;
    var at16k = downsampleBuffer(merged, inRate, TARGET_RATE);
    return encodeWavMono16Le(at16k, TARGET_RATE);
  };

  global.MicRecorder = MicRecorder;
})(window);

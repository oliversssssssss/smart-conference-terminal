class Voice extends AudioWorkletProcessor {
  constructor() {
    super()
    this.samples = new Int16Array(320)
    this.index = this.phase = this.sum = this.count = 0
  }
  process(inputs) {
    const channel = inputs[0][0]
    if (channel) for (const v of channel) {
      this.sum += v
      this.count++
      this.phase += 16000
      if (this.phase >= sampleRate) {
        this.phase -= sampleRate
        this.samples[this.index++] = Math.max(-32768, Math.min(32767, this.sum * 32767 / this.count))
        this.sum = this.count = 0
        if (this.index === 320) {
          this.port.postMessage(this.samples.buffer)
          this.index = 0
        }
      }
    }
    return true
  }
}
registerProcessor('voice', Voice)

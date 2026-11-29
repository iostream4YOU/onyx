import AVFoundation
import Foundation

/// Full-duplex audio with Apple's voice processing (the echo cancellation FaceTime uses).
///
/// The mic signal is echo-cancelled, converted to 16 kHz mono int16 and streamed to the engine.
/// ONYX's speech plays through the *same* engine, so the canceller knows exactly what to
/// subtract. That is what lets ONYX keep listening while it talks, and stop when you interrupt.
final class AudioIO {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private var converter: AVAudioConverter?
    private let micFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
    private let playFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24000, channels: 1, interleaved: false)!

    var onMic: ((Data) -> Void)?
    var onPlayed: ((Int) -> Void)?
    var shouldStream: () -> Bool = { true }
    private(set) var running = false
    private(set) var echoCancelling = false

    /// Asks for the microphone if needed, then starts. Calls back on the main queue.
    func start(completion: @escaping (Bool) -> Void) {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            completion(startEngine())
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                DispatchQueue.main.async { completion(granted && self.startEngine()) }
            }
        default:
            Log.write("audio: microphone access denied")
            completion(false)
        }
    }

    private func startEngine() -> Bool {
        guard !running else { return true }
        let input = engine.inputNode
        do {
            try input.setVoiceProcessingEnabled(true)
            echoCancelling = true
            // Don't turn down the user's music and videos while ONYX's mic is open.
            input.voiceProcessingOtherAudioDuckingConfiguration =
                AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
        } catch {
            Log.write("audio: voice processing unavailable (\(error.localizedDescription)); no echo cancellation")
        }
        let inFormat = input.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0, let conv = AVAudioConverter(from: inFormat, to: micFormat) else {
            Log.write("audio: no usable input format \(inFormat)")
            return false
        }
        if inFormat.channelCount > 1 { conv.channelMap = [0] }  // the processed channel
        converter = conv
        input.installTap(onBus: 0, bufferSize: 1600, format: inFormat) { [weak self] buffer, _ in
            self?.forward(buffer)
        }
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        engine.prepare()
        do {
            try engine.start()
            player.play()
            running = true
            Log.write("audio: running, echo cancellation \(echoCancelling), input \(inFormat)")
            return true
        } catch {
            Log.write("audio: engine failed to start: \(error.localizedDescription)")
            return false
        }
    }

    private func forward(_ buffer: AVAudioPCMBuffer) {
        guard shouldStream(), let converter else { return }
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * micFormat.sampleRate / buffer.format.sampleRate + 64)
        guard let out = AVAudioPCMBuffer(pcmFormat: micFormat, frameCapacity: capacity) else { return }
        var supplied = false
        var error: NSError?
        converter.convert(to: out, error: &error) { _, status in
            if supplied { status.pointee = .noDataNow; return nil }
            supplied = true
            status.pointee = .haveData
            return buffer
        }
        guard error == nil, out.frameLength > 0, let ch = out.int16ChannelData else { return }
        onMic?(Data(bytes: ch[0], count: Int(out.frameLength) * 2))
    }

    /// Queue a chunk of speech (int16 mono). `onPlayed(id)` fires once it has actually been heard.
    func play(id: Int, sampleRate: Double, pcm: Data) {
        guard running else { onPlayed?(id); return }
        let frames = pcm.count / 2
        guard frames > 0, let buf = AVAudioPCMBuffer(pcmFormat: playFormat, frameCapacity: AVAudioFrameCount(frames)) else {
            onPlayed?(id); return
        }
        buf.frameLength = AVAudioFrameCount(frames)
        let dst = buf.floatChannelData![0]
        pcm.withUnsafeBytes { raw in
            let src = raw.bindMemory(to: Int16.self)
            for i in 0..<frames { dst[i] = Float(src[i]) / 32768 }
        }
        _ = sampleRate  // Kokoro speaks at 24 kHz, the rate the player node is connected at
        player.scheduleBuffer(buf, completionCallbackType: .dataPlayedBack) { [weak self] _ in
            self?.onPlayed?(id)
        }
        if !player.isPlaying { player.play() }
    }

    /// Barge-in: silence immediately and drop everything queued.
    func stopPlayback() {
        player.stop()
        player.play()
    }

    func stop() {
        guard running else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        running = false
    }
}

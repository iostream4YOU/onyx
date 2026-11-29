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
    /// Frequency bands of the mic (you) and of what's playing (ONYX), ~30 times a second.
    var onBands: ((_ mic: [Float]?, _ out: [Float]?) -> Void)?
    private let micSpectrum = Spectrum()
    private let outSpectrum = Spectrum()
    var shouldStream: () -> Bool = { true }
    /// Called when the engine started but no mic audio arrived (macOS sometimes stalls a fresh engine).
    var onStall: (() -> Void)?
    private var tapCalls = 0
    private(set) var running = false
    private(set) var echoCancelling = false
    /// Whether the last start() found the engine already running (so nothing new started).
    private(set) var lastStartReused = false
    /// Every engine operation runs on this queue, in order: starting the engine can take a while
    /// (seconds the very first time in a process), and that must never block the UI thread.
    private let q = DispatchQueue(label: "onyx.audio", qos: .userInteractive)

    /// Do the audio system's one-time setup (about 4 s on first use in a process) at launch,
    /// without turning the microphone on, so the first press of a talk key captures your first word.
    func prewarm() {
        q.async { [self] in
            guard !running, AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else { return }
            let t0 = Date()
            _ = engine.inputNode.outputFormat(forBus: 0)
            _ = engine.outputNode.outputFormat(forBus: 0)
            Log.write(String(format: "audio: prewarmed in %.2f s (mic still off)", Date().timeIntervalSince(t0)))
        }
    }

    /// Asks for the microphone if needed, then starts. Calls back on the main queue.
    /// `echoCancel: false` starts a plain mic in ~0.1 s (used while a talk key is held, when ONYX is
    /// silent anyway); with echo cancellation the first start can take a retry.
    func start(echoCancel: Bool = true, completion: @escaping (Bool) -> Void) {
        let run = { [self] in
            q.async { [self] in
                let reused = running
                let ok = startEngine(echoCancel: echoCancel)
                DispatchQueue.main.async { self.lastStartReused = reused; completion(ok) }
            }
        }
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            run()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                if granted { run() } else { DispatchQueue.main.async { completion(false) } }
            }
        default:
            Log.write("audio: microphone access denied")
            completion(false)
        }
    }

    private func startEngine(echoCancel: Bool = true) -> Bool {
        guard !running else { return true }
        if !echoCancel {
            if attempt(aec: false, ducking: false) { return true }
            teardown()
            return false
        }
        // Voice processing can fail to initialise (Core Audio -10875) depending on the audio devices.
        // Try the best configuration first and fall back step by step, logging what worked.
        // On this M2 the first voice-processing start on a fresh engine fails with -10875 and a retry
        // succeeds, so try echo cancellation twice before falling back to a plain mic.
        for (aec, ducking) in [(true, false), (true, false), (false, false)] {
            if attempt(aec: aec, ducking: ducking) { return true }
            teardown()
        }
        return false
    }

    private func attempt(aec: Bool, ducking: Bool) -> Bool {
        let input = engine.inputNode
        if aec {
            do {
                try input.setVoiceProcessingEnabled(true)
            } catch {
                Log.write("audio: voice processing unavailable: \(error.localizedDescription)")
                return false
            }
            if ducking {
                // Don't turn down the user's music and videos while ONYX's mic is open.
                input.voiceProcessingOtherAudioDuckingConfiguration =
                    AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
            }
        }
        let inFormat = input.outputFormat(forBus: 0)
        let outFormat = engine.outputNode.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0 else {
            Log.write("audio: no usable input format \(inFormat)")
            return false
        }
        input.installTap(onBus: 0, bufferSize: 1600, format: inFormat) { [weak self] buffer, _ in
            self?.forward(buffer)
        }
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        // ONYX's own voice, as actually played, drives the visualiser while it speaks.
        let mixFormat = engine.mainMixerNode.outputFormat(forBus: 0)
        engine.mainMixerNode.installTap(onBus: 0, bufferSize: 1024, format: mixFormat) { [weak self] buffer, _ in
            guard let self, let ch = buffer.floatChannelData, buffer.frameLength > 0 else { return }
            let bands = self.outSpectrum.bands(ch[0], count: Int(buffer.frameLength), sampleRate: mixFormat.sampleRate)
            DispatchQueue.main.async { self.onBands?(nil, bands) }
        }
        engine.prepare()
        do {
            try engine.start()
            player.play()
            running = true
            echoCancelling = aec
            tapCalls = 0
            let started = Date()
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
                guard let self, self.running, self.tapCalls == 0 else { return }
                Log.write("audio: no mic audio \(String(format: "%.1f", Date().timeIntervalSince(started)))s after start: stalled")
                self.onStall?()
            }
            Log.write("audio: running (echo cancellation \(aec), ducking control \(ducking)) in \(inFormat) out \(outFormat)")
            return true
        } catch {
            Log.write("audio: start failed (aec \(aec), ducking \(ducking)): \(error.localizedDescription) in \(inFormat) out \(outFormat)")
            return false
        }
    }

    private func teardown() {
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        engine.mainMixerNode.removeTap(onBus: 0)
        if engine.attachedNodes.contains(player) { engine.detach(player) }
        try? engine.inputNode.setVoiceProcessingEnabled(false)
        engine.reset()
    }

    private var forwarded = 0
    private var resamplePos: Double = 0

    /// Echo-cancelled input arrives as several channels at 48 kHz (channel 0 is the processed one).
    /// Take channel 0 and resample to 16 kHz mono int16 by linear interpolation: simple and robust,
    /// where AVAudioConverter failed silently on the 5-channel voice-processing format.
    private func forward(_ buffer: AVAudioPCMBuffer) {
        tapCalls += 1
        guard shouldStream(), let channels = buffer.floatChannelData else { return }
        let n = Int(buffer.frameLength)
        guard n > 0 else { return }
        let src = channels[0]
        let step = buffer.format.sampleRate / micFormat.sampleRate  // 3.0 for 48 kHz
        var out = [Int16]()
        out.reserveCapacity(Int(Double(n) / step) + 2)
        var pos = resamplePos
        while pos < Double(n - 1) {
            let i = Int(pos), frac = Float(pos - Double(i))
            let v = src[i] * (1 - frac) + src[i + 1] * frac
            out.append(Int16(max(-1, min(1, v)) * 32767))
            pos += step
        }
        resamplePos = pos - Double(n)  // carry the phase into the next buffer
        let slices = max(1, n / 1600)
        for k in 0..<slices {
            let count = n / slices
            let bands = micSpectrum.bands(src.advanced(by: k * count), count: count, sampleRate: buffer.format.sampleRate)
            DispatchQueue.main.asyncAfter(deadline: .now() + Double(k) * 0.033) { [weak self] in self?.onBands?(bands, nil) }
        }
        forwarded += 1
        if forwarded == 1 || forwarded % 500 == 0 {
            Log.write("audio: forwarded \(forwarded) mic buffers (\(n) frames at \(Int(buffer.format.sampleRate)) Hz -> \(out.count) samples)")
        }
        out.withUnsafeBufferPointer { onMic?(Data(buffer: $0)) }
    }

    /// Queue a chunk of speech (int16 mono). `onPlayed(id)` fires once it has actually been heard.
    func play(id: Int, sampleRate: Double, pcm: Data) {
        q.async { [self] in schedule(id: id, sampleRate: sampleRate, pcm: pcm) }
    }

    private func schedule(id: Int, sampleRate: Double, pcm: Data) {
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
        if !player.isPlaying && player.engine != nil && engine.isRunning { player.play() }
    }

    /// Barge-in: silence immediately and drop everything queued.
    func stopPlayback() {
        q.async { [self] in
            // AVAudioPlayerNode raises an Objective-C exception (which aborts the app) if it's told to
            // play while it isn't attached to a running engine, e.g. a talk key pressed with the mic off.
            guard running, player.engine != nil, engine.isRunning else { return }
            player.stop()
            player.play()
        }
    }

    /// Release the microphone completely (the orange indicator goes away).
    func stop() {
        q.async { [self] in
            guard running else { return }
            teardown()
            running = false
            echoCancelling = false
            resamplePos = 0
            forwarded = 0
            Log.write("audio: stopped (microphone released)")
        }
    }
}

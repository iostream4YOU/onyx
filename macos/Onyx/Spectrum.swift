import Accelerate
import Foundation

/// Real-time frequency bands for the voice visualiser (FFT with Accelerate's vDSP).
/// Bands are log-spaced from 90 Hz to 5 kHz, where speech lives, and scaled from dB to 0...1.
final class Spectrum {
    private let n = 1024
    private let log2n = vDSP_Length(10)
    private let setup: FFTSetup
    private var window: [Float]

    init() {
        setup = vDSP_create_fftsetup(10, FFTRadix(kFFTRadix2))!
        window = [Float](repeating: 0, count: 1024)
        vDSP_hann_window(&window, vDSP_Length(n), Int32(vDSP_HANN_NORM))
    }

    deinit { vDSP_destroy_fftsetup(setup) }

    func bands(_ x: UnsafePointer<Float>, count: Int, sampleRate: Double, bars: Int = 9) -> [Float] {
        var input = [Float](repeating: 0, count: n)
        let m = min(count, n)
        for i in 0..<m { input[i] = x[count - m + i] * window[i] }
        var real = [Float](repeating: 0, count: n / 2)
        var imag = [Float](repeating: 0, count: n / 2)
        var mags = [Float](repeating: 0, count: n / 2)
        real.withUnsafeMutableBufferPointer { rp in
            imag.withUnsafeMutableBufferPointer { ip in
                var split = DSPSplitComplex(realp: rp.baseAddress!, imagp: ip.baseAddress!)
                input.withUnsafeBufferPointer { inp in
                    inp.baseAddress!.withMemoryRebound(to: DSPComplex.self, capacity: n / 2) {
                        vDSP_ctoz($0, 2, &split, 1, vDSP_Length(n / 2))
                    }
                }
                vDSP_fft_zrip(setup, &split, 1, log2n, FFTDirection(FFT_FORWARD))
                vDSP_zvabs(&split, 1, &mags, 1, vDSP_Length(n / 2))
            }
        }
        let binHz = sampleRate / Double(n)
        let lo = 90.0, hi = 5000.0
        var out = [Float]()
        for b in 0..<bars {
            let f0 = lo * pow(hi / lo, Double(b) / Double(bars))
            let f1 = lo * pow(hi / lo, Double(b + 1) / Double(bars))
            let i0 = max(1, Int(f0 / binHz)), i1 = min(n / 2, max(Int(f0 / binHz) + 2, Int(f1 / binHz)))
            var peak: Float = 0
            for i in i0..<i1 { peak = max(peak, mags[i]) }
            let db = 20 * log10(peak / Float(n) + 1e-9)  // about -100 (silence) to 0 dB
            out.append(max(0, min(1, (db + 72) / 50)))
        }
        return out
    }
}

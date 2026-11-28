import Foundation

/// Tiny append-only log at ~/.onyx/app.log for diagnosing the UI side.
enum Log {
    private static let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".onyx/app.log")
    private static let queue = DispatchQueue(label: "onyx.log")
    private static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss.SSS"
        return f
    }()

    static func write(_ message: String) {
        let line = "\(formatter.string(from: Date())) \(message)\n"
        queue.async {
            guard let data = line.data(using: .utf8) else { return }
            if let h = try? FileHandle(forWritingTo: url) {
                h.seekToEndOfFile()
                h.write(data)
                try? h.close()
            } else {
                try? data.write(to: url)
            }
        }
    }
}

import Foundation

/// Runs the Python engine (`python -m onyx.server`) and speaks its JSON-lines protocol.
final class Backend {
    private let model: OnyxModel
    private var process: Process?
    private var input: FileHandle?
    private var buffer = Data()
    private var stopping = false
    private var restarts = 0

    init(model: OnyxModel) { self.model = model }

    /// The project folder that holds `.venv` and the `onyx` package.
    static func projectRoot() -> URL {
        if let env = ProcessInfo.processInfo.environment["ONYX_ROOT"], !env.isEmpty {
            return URL(fileURLWithPath: env)
        }
        if let s = Bundle.main.object(forInfoDictionaryKey: "OnyxRoot") as? String, !s.isEmpty {
            return URL(fileURLWithPath: s)
        }
        return Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
    }

    func start() {
        let root = Self.projectRoot()
        let python = root.appendingPathComponent(".venv/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            report(["type": "error", "message": "Can't find ONYX's Python environment at \(python.path)"])
            return
        }
        let p = Process()
        p.executableURL = python
        p.arguments = ["-m", "onyx.server"]
        p.currentDirectoryURL = root
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env

        let inPipe = Pipe(), outPipe = Pipe()
        p.standardInput = inPipe
        p.standardOutput = outPipe
        let log = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".onyx/server.log")
        try? FileManager.default.createDirectory(at: log.deletingLastPathComponent(), withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: log.path, contents: nil)
        p.standardError = try? FileHandle(forWritingTo: log)

        outPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            self?.consume(handle.availableData)
        }
        p.terminationHandler = { [weak self] _ in
            guard let self, !self.stopping else { return }
            self.restarts += 1
            guard self.restarts <= 5 else {
                self.report(["type": "error", "message": "ONYX's engine keeps stopping. See ~/.onyx/server.log"])
                return
            }
            self.report(["type": "status", "state": "starting", "detail": "Restarting the engine"])
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.start() }
        }
        do {
            try p.run()
            process = p
            input = inPipe.fileHandleForWriting
        } catch {
            report(["type": "error", "message": "Couldn't start the engine: \(error.localizedDescription)"])
        }
    }

    private func consume(_ data: Data) {
        guard !data.isEmpty else { return }
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer.subdata(in: buffer.startIndex..<nl)
            buffer.removeSubrange(buffer.startIndex...nl)
            if let obj = try? JSONSerialization.jsonObject(with: line) as? [String: Any] {
                report(obj)
            }
        }
    }

    private func report(_ event: [String: Any]) {
        DispatchQueue.main.async { self.model.handle(event) }
    }

    /// One writer at a time: mic audio arrives on the audio thread while commands come from the UI.
    private let writeQueue = DispatchQueue(label: "onyx.backend.write")

    func send(_ command: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: command) else { return }
        writeQueue.async { [weak self] in
            guard let input = self?.input else { return }
            try? input.write(contentsOf: data + Data([0x0A]))
        }
    }

    func stop() {
        stopping = true
        send(["type": "quit"])
        try? input?.close()
        process?.terminate()
    }
}

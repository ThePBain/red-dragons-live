// Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
// Batch OCR with Apple's Vision framework (no installs needed).
// usage: ocr <dir-of-images> [k n]  → one JSON object per line:
//   {"file": "00012.png", "text": [{"s": "18:33", "x": 0.6, "y": 0.1, "w": 0.2, "h": 0.15, "c": 0.98}, ...]}
// Boxes are normalized with y measured from the top.
import Foundation
import Vision

let dir = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "."
let files = (try? FileManager.default.contentsOfDirectory(atPath: dir))?
    .filter { $0.hasSuffix(".png") || $0.hasSuffix(".jpg") }.sorted() ?? []
// optional sharding: ocr <dir> <k> <n> handles every n-th file starting at k
let k = CommandLine.arguments.count > 3 ? Int(CommandLine.arguments[2]) ?? 0 : 0
let n = CommandLine.arguments.count > 3 ? Int(CommandLine.arguments[3]) ?? 1 : 1

for (i, f) in files.enumerated() where i % n == k {
    let url = URL(fileURLWithPath: dir).appendingPathComponent(f)
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    let handler = VNImageRequestHandler(url: url, options: [:])
    var out: [[String: Any]] = []
    if (try? handler.perform([req])) != nil {
        for obs in req.results ?? [] {
            guard let top = obs.topCandidates(1).first else { continue }
            let b = obs.boundingBox
            out.append(["s": top.string, "c": top.confidence,
                        "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height])
        }
    }
    let line: [String: Any] = ["file": f, "text": out]
    if let data = try? JSONSerialization.data(withJSONObject: line),
       let s = String(data: data, encoding: .utf8) { print(s) }
}

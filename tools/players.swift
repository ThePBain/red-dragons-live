// Find people in hockey frames with Apple Vision (no installs). Number reading, colours and
// the on-ice check happen in python (players.py): Vision's text reader can't read jerseys.
// usage: players <dir-of-jpgs> [k n]   (k n: shard, handle every n-th file starting at k)
// One JSON line per frame:
//   {"file": "...", "w": 1920, "h": 1080, "people": [{"x":..,"y":..,"w":..,"h":..}]}   (pixels, y from top)
import CoreImage
import Foundation
import ImageIO
import Vision

let args = CommandLine.arguments
let dir = args.count > 1 ? args[1] : "."
let k = args.count > 3 ? Int(args[2]) ?? 0 : 0
let n = args.count > 3 ? Int(args[3]) ?? 1 : 1
let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [])
    .filter { $0.hasSuffix(".jpg") || $0.hasSuffix(".png") }.sorted()


for (idx, f) in files.enumerated() where idx % n == k {
    let url = URL(fileURLWithPath: dir).appendingPathComponent(f)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { continue }
    let W = Double(img.width), H = Double(img.height)
    // Players are small in a wide shot, so detect on overlapping tiles and merge.
    var boxes: [CGRect] = []
    let cols = 4, rows = 3
    let tw = W / Double(cols) * 1.5, th = H / Double(rows) * 1.5
    for r in 0..<rows {
        for c in 0..<cols {
            let tx = min(W - tw, max(0, Double(c) * W / Double(cols) - tw / 6))
            let ty = min(H - th, max(0, Double(r) * H / Double(rows) - th / 6))
            guard let tile = img.cropping(to: CGRect(x: tx, y: ty, width: tw, height: th)) else { continue }
            let req = VNDetectHumanRectanglesRequest()
            req.upperBodyOnly = false
            try? VNImageRequestHandler(cgImage: tile, options: [:]).perform([req])
            for obs in req.results ?? [] where obs.confidence > 0.3 {
                let bb = obs.boundingBox
                boxes.append(CGRect(x: tx + bb.minX * tw, y: ty + (1 - bb.maxY) * th,
                                    width: bb.width * tw, height: bb.height * th))
            }
        }
    }
    // merge duplicates from overlapping tiles (keep the larger box)
    boxes.sort { $0.width * $0.height > $1.width * $1.height }
    var kept: [CGRect] = []
    for b in boxes {
        let dup = kept.contains { k in
            let i = k.intersection(b)
            return !i.isNull && i.width * i.height > 0.5 * min(k.width * k.height, b.width * b.height)
        }
        if !dup { kept.append(b) }
    }
    var people: [[String: Any]] = []
    for bb in kept where bb.height >= 40 {
        people.append(["x": Int(bb.minX), "y": Int(bb.minY), "w": Int(bb.width), "h": Int(bb.height)])
    }
    let line: [String: Any] = ["file": f, "w": Int(W), "h": Int(H), "people": people]
    if let d = try? JSONSerialization.data(withJSONObject: line), let s = String(data: d, encoding: .utf8) {
        print(s)
    }
}

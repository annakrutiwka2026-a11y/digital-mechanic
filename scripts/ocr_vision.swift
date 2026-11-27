// Распознавание текста на изображениях страниц через Apple Vision (macOS 13+), русский и английский.
// Вывод: одна строка JSON на изображение {"path": ..., "lines": [{"t": текст, "b": [x0, y0, x1, y1]}]},
// координаты в долях ширины и высоты, начало в левом верхнем углу.
// Сборка: swiftc -O scripts/ocr_vision.swift -o var/ocr_vision
import AppKit
import Foundation
import Vision

func esc(_ s: String) -> String {
    let data = try! JSONSerialization.data(withJSONObject: [s], options: [])
    let str = String(data: data, encoding: .utf8)!
    return String(str.dropFirst().dropLast())
}

for path in CommandLine.arguments.dropFirst() {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        print("{\"path\": \(esc(path)), \"lines\": [], \"error\": true}")
        continue
    }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["ru-RU", "en-US"]
    req.usesLanguageCorrection = true
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    try? handler.perform([req])
    let obs = (req.results ?? []).sorted { a, b in
        let ya = 1 - a.boundingBox.maxY, yb = 1 - b.boundingBox.maxY
        if abs(ya - yb) > 0.006 { return ya < yb }
        return a.boundingBox.minX < b.boundingBox.minX
    }
    var parts: [String] = []
    for o in obs {
        guard let t = o.topCandidates(1).first else { continue }
        let bb = o.boundingBox
        let box = String(format: "[%.4f, %.4f, %.4f, %.4f]", bb.minX, 1 - bb.maxY, bb.maxX, 1 - bb.minY)
        parts.append("{\"t\": \(esc(t.string)), \"b\": \(box)}")
    }
    print("{\"path\": \(esc(path)), \"lines\": [\(parts.joined(separator: ", "))]}")
    fflush(stdout)
}

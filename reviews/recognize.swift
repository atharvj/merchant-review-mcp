// Read a validated screenshot from stdin. Vision uses normalized bottom-left coordinates.
import Foundation
import Vision

struct Line: Encodable {
    let text: String
    let confidence: Float
    let box: [CGFloat]
}
let bytes = FileHandle.standardInput.readDataToEndOfFile()
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["en-US"]
request.usesLanguageCorrection = false
try VNImageRequestHandler(data: bytes, options: [:]).perform([request])
let lines = (request.results ?? []).compactMap { observation -> Line? in
    guard let candidate = observation.topCandidates(1).first else { return nil }
    let r = observation.boundingBox
    return Line(text: candidate.string, confidence: candidate.confidence,
                box: [r.minX, 1 - r.maxY, r.width, r.height])
}
FileHandle.standardOutput.write(try JSONEncoder().encode(lines))

// Read JPEGs from stdin in memory. A failed frame does not shift later labels.
import Foundation
import Vision

struct Line: Encodable {
    let text: String
    let x,y,w,h,confidence: Double
}

func read(_ image: String) throws -> [Line] {
    guard let data=Data(base64Encoded:image) else { return [] }
    let request=VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.recognitionLanguages = ["ru-RU","en-US"]
    try VNImageRequestHandler(data:data, options:[:]).perform([request])
    return (request.results ?? []).prefix(100).compactMap { item in
        guard let best=item.topCandidates(1).first else { return nil }
        let box=item.boundingBox
        return Line(text:best.string,x:box.midX,y:1-box.midY,w:box.width,h:box.height,
                    confidence:Double(best.confidence))
    }
}
do {
    let frames=try JSONDecoder().decode([String].self, from:FileHandle.standardInput.readDataToEndOfFile())
    guard frames.count <= 12 else { exit(2) }
    let result=try frames.map { image in try autoreleasepool { try read(image) } }
    FileHandle.standardOutput.write(try JSONEncoder().encode(result))
} catch {
    exit(1)
}

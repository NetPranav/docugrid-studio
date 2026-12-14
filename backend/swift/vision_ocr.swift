import CoreImage
import Foundation
import Vision

struct Point2D: Codable {
    let x: Double
    let y: Double
}

struct BBox2D: Codable {
    let x: Double
    let y: Double
    let w: Double
    let h: Double
}

struct OCRLine: Codable {
    let text: String
    let confidence: Double
    let bbox: BBox2D
    let topLeft: Point2D
    let topRight: Point2D
    let bottomRight: Point2D
    let bottomLeft: Point2D
}

struct OCRResult: Codable {
    let width: Int
    let height: Int
    let lines: [OCRLine]
}

enum OCRError: Error {
    case invalidArgs
    case imageLoadFailed(String)
    case cgImageCreationFailed
}

func runOCR(imagePath: String) throws -> OCRResult {
    let url = URL(fileURLWithPath: imagePath)
    guard let ciImage = CIImage(contentsOf: url, options: [.applyOrientationProperty: true]) else {
        throw OCRError.imageLoadFailed(imagePath)
    }

    let origWidth = Int(round(ciImage.extent.width))
    let origHeight = Int(round(ciImage.extent.height))
    let maxDim = max(origWidth, origHeight)

    let targetImage: CIImage
    if maxDim < 2400 {
        let scaleFilter = CIFilter(name: "CILanczosScaleTransform")!
        scaleFilter.setValue(ciImage, forKey: kCIInputImageKey)
        scaleFilter.setValue(2.0, forKey: kCIInputScaleKey)
        scaleFilter.setValue(1.0, forKey: kCIInputAspectRatioKey)
        targetImage = scaleFilter.outputImage ?? ciImage
    } else {
        targetImage = ciImage
    }

    let ctx = CIContext(options: [.useSoftwareRenderer: false])
    guard let cgImg = ctx.createCGImage(targetImage, from: targetImage.extent) else {
        throw OCRError.cgImageCreationFailed
    }

    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    req.customWords = [
        "Sml", "Sml Prac", "Prac", "Lec", "Simulator", "Trg", "Trg Area",
        "PGME", "FPV", "DIV", "CADRE", "INAV", "Betaflight", "Assy", "assy",
        "Integ", "Dscn", "Maint", "Obst", "Adv", "Distr", "AI",
        "1st", "2nd", "3rd", "4th",
        "0900hr", "0930hr", "1000hr", "1100hr", "1230hr", "1330hr", "1500hr", "2200hr"
    ]

    let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
    try handler.perform([req])

    var lines: [OCRLine] = []
    for obs in req.results ?? [] {
        guard let candidate = obs.topCandidates(1).first else { continue }
        let box = obs.boundingBox
        let bbox = BBox2D(
            x: Double(box.minX),
            y: Double(1.0 - box.maxY),
            w: Double(box.width),
            h: Double(box.height)
        )
        let tl = Point2D(x: Double(obs.topLeft.x), y: Double(1.0 - obs.topLeft.y))
        let tr = Point2D(x: Double(obs.topRight.x), y: Double(1.0 - obs.topRight.y))
        let br = Point2D(x: Double(obs.bottomRight.x), y: Double(1.0 - obs.bottomRight.y))
        let bl = Point2D(x: Double(obs.bottomLeft.x), y: Double(1.0 - obs.bottomLeft.y))

        lines.append(OCRLine(
            text: candidate.string,
            confidence: Double(candidate.confidence),
            bbox: bbox,
            topLeft: tl,
            topRight: tr,
            bottomRight: br,
            bottomLeft: bl
        ))
    }

    return OCRResult(width: origWidth, height: origHeight, lines: lines)
}

do {
    let args = CommandLine.arguments
    guard args.count >= 2 else {
        fputs("Usage: vision_ocr <image_path>\n", stderr)
        exit(2)
    }
    let result = try runOCR(imagePath: args[1])
    let encoder = JSONEncoder()
    let data = try encoder.encode(result)
    if let jsonStr = String(data: data, encoding: .utf8) {
        print(jsonStr)
    }
} catch {
    fputs("vision_ocr error: \(error)\n", stderr)
    exit(1)
}

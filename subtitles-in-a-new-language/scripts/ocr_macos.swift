// ocr_macos.swift -- the text reader built into macOS (Vision) as a small program.
// ocr.py compiles it and talks to it; there is no need to start it by hand.
//
//   ocr_macos languages             prints the codes of the languages this system can read, one per line
//   ocr_macos read es-ES,en-US      reads pictures from standard input until the input ends
//   ocr_macos read auto             the same, but Vision recognises the language of every line by itself
//
// Input, for every picture: a line "WIDTH HEIGHT CHANNELS" (1 = gray, 3 = RGB), then the pixels, row by row.
// Output, for every picture: one line of JSON, a list of [text, confidence, left, top, right, bottom].
// Places are in pixels, counted from the top left corner.
import CoreGraphics
import Foundation
import Vision

struct Picture {
    let width: Int, height: Int, channels: Int
    let pixels: Data
}

/// The next picture from standard input, or nil when there are no more.
func nextPicture() -> Picture? {
    guard let header = readLine() else { return nil }
    let numbers = header.split(separator: " ").compactMap { Int($0) }
    guard numbers.count == 3 else { return nil }
    let (width, height, channels) = (numbers[0], numbers[1], numbers[2])
    let size = width * height * channels
    var pixels = Data(count: size)
    let received = pixels.withUnsafeMutableBytes { fread($0.baseAddress, 1, size, stdin) }
    guard received == size else { return nil }
    return Picture(width: width, height: height, channels: channels, pixels: pixels)
}

func image(of picture: Picture) -> CGImage? {
    guard let provider = CGDataProvider(data: picture.pixels as CFData) else { return nil }
    let colours = picture.channels == 1 ? CGColorSpaceCreateDeviceGray() : CGColorSpaceCreateDeviceRGB()
    return CGImage(width: picture.width, height: picture.height,
                   bitsPerComponent: 8, bitsPerPixel: 8 * picture.channels,
                   bytesPerRow: picture.width * picture.channels, space: colours,
                   bitmapInfo: CGBitmapInfo(rawValue: 0), provider: provider,
                   decode: nil, shouldInterpolate: false, intent: .defaultIntent)
}

func request(languages: [String]) -> VNRecognizeTextRequest {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    // "Correction" replaces unusual words with common ones; names and slang must stay as they are written.
    request.usesLanguageCorrection = false
    if !languages.isEmpty {
        request.recognitionLanguages = languages
    } else if #available(macOS 13.0, *) {
        request.automaticallyDetectsLanguage = true
    }
    return request
}

/// Texts of one picture as rows ready for JSON.
func readTexts(in picture: Picture, languages: [String]) -> [[Any]] {
    guard let image = image(of: picture) else { return [] }
    let request = request(languages: languages)
    do {
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    } catch {
        FileHandle.standardError.write("\(error.localizedDescription)\n".data(using: .utf8)!)
        return []
    }
    let width = Double(picture.width), height = Double(picture.height)
    return (request.results ?? []).compactMap { found in
        guard let best = found.topCandidates(1).first else { return nil }
        let box = found.boundingBox                 // in parts of the picture, from the bottom left corner
        return [best.string, Double(best.confidence),
                box.minX * width, (1 - box.maxY) * height, box.maxX * width, (1 - box.minY) * height]
    }
}

let arguments = CommandLine.arguments
if arguments.count == 2, arguments[1] == "languages" {
    let codes = (try? request(languages: []).supportedRecognitionLanguages()) ?? []
    print(codes.joined(separator: "\n"))
} else if arguments.count == 3, arguments[1] == "read" {
    setvbuf(stdout, nil, _IOLBF, 0)                 // every answer leaves at once: ocr.py waits for it
    let languages = arguments[2] == "auto" ? [] : arguments[2].split(separator: ",").map(String.init)
    while let picture = nextPicture() {
        autoreleasepool {
            let texts = readTexts(in: picture, languages: languages)
            let json = try! JSONSerialization.data(withJSONObject: texts, options: [.withoutEscapingSlashes])
            print(String(data: json, encoding: .utf8)!)
        }
    }
} else {
    let usage = "Usage: ocr_macos languages | ocr_macos read es-ES,en-US | ocr_macos read auto\n"
    FileHandle.standardError.write(usage.data(using: .utf8)!)
    exit(2)
}

// Decode only the supplied upload; never open URLs or perform document actions.
import Foundation
import AppKit
import ImageIO
import PDFKit
import Vision
import UniformTypeIdentifiers

struct InvalidMedia: Error {}
func require(_ condition: Bool) throws {
    if !condition { throw InvalidMedia() }
}

func visibleText(_ image: CGImage) throws -> String {
    // Vision rejects single-pixel swatches. There is no readable line in a thumbnail this small.
    if max(image.width,image.height) < 16 { return "" }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    let supported = try request.supportedRecognitionLanguages()
    request.recognitionLanguages = ["ko-KR", "en-US"].filter { supported.contains($0) }
    try VNImageRequestHandler(cgImage: image).perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
}

func inspect(_ type: String, data: Data, output: URL) throws -> [String: Any] {
    if type == "pdf" {
        guard let document = PDFDocument(data: data), !document.isLocked, document.pageCount > 0 else {
            throw InvalidMedia()
        }
        var pages: [String] = []
        for index in 0..<min(document.pageCount, 12) {
            try autoreleasepool {
                guard let page = document.page(at: index) else { throw InvalidMedia() }
                var text = page.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                if text.isEmpty {
                    let bounds = page.bounds(for: .cropBox)
                    try require(bounds.width.isFinite && bounds.height.isFinite && bounds.width > 0 && bounds.height > 0)
                    let scale = 1500 / max(bounds.width,bounds.height)
                    let thumbnail = page.thumbnail(of: NSSize(width: max(1,bounds.width*scale), height: max(1,bounds.height*scale)), for: .cropBox)
                    guard let image = thumbnail.cgImage(forProposedRect: nil, context: nil, hints: nil) else { throw InvalidMedia() }
                    text = try visibleText(image)
                }
                pages.append(String(text.prefix(12000)))
            }
        }
        return ["pages": pages, "totalPages": document.pageCount]
    }
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          CGImageSourceGetCount(source) == 1,
          let uti = CGImageSourceGetType(source) as String?,
          let properties = CGImageSourceCopyPropertiesAtIndex(source,0,nil) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? Int,
          let height = properties[kCGImagePropertyPixelHeight] as? Int else { throw InvalidMedia() }
    let types = ["png":UTType.png.identifier, "jpeg":UTType.jpeg.identifier, "webp":UTType.webP.identifier]
    try require(uti == types[type] && width > 0 && height > 0 && width <= 12000 && height <= 12000 && width*height <= 20000000)
    let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                      kCGImageSourceCreateThumbnailWithTransform: true,
                                      kCGImageSourceThumbnailMaxPixelSize: 2200,
                                      kCGImageSourceShouldCacheImmediately: true]
    guard let thumbnail = CGImageSourceCreateThumbnailAtIndex(source,0,options as CFDictionary),
          let color = CGColorSpace(name: CGColorSpace.sRGB),
          let canvas = CGContext(data: nil,width: thumbnail.width,height: thumbnail.height,bitsPerComponent: 8,
                                 bytesPerRow: 0,space: color,bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
          let target = CGImageDestinationCreateWithURL(output as CFURL,UTType.png.identifier as CFString,1,nil)
    else { throw InvalidMedia() }
    // Flatten transparency onto the same background that OCR and the model receive.
    let frame = CGRect(x: 0,y: 0,width: thumbnail.width,height: thumbnail.height)
    canvas.setFillColor(CGColor(gray: 1,alpha: 1))
    canvas.fill(frame)
    canvas.draw(thumbnail,in: frame)
    guard let image = canvas.makeImage() else { throw InvalidMedia() }
    CGImageDestinationAddImage(target,image,nil)
    try require(CGImageDestinationFinalize(target))
    return ["ocr": try visibleText(image)]
}

do {
    let args = CommandLine.arguments
    try require(args.count == 4)
    let data = try Data(contentsOf: URL(fileURLWithPath: args[2]))
    try require(!data.isEmpty && data.count <= 4*1024*1024)
    let result = try inspect(args[1],data: data,output: URL(fileURLWithPath: args[3]))
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: result))
} catch {
    exit(1)
}

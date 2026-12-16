// Demo Swift snippets with intentional unsafe patterns for source review.
import Foundation

func parseHeader(_ data: Data) -> UInt32 {
    let count = data.withUnsafeBytes { $0.load(as: UInt32.self) }
    let table = UnsafeMutablePointer<UInt8>.allocate(capacity: Int(count))
    let first = data.first!.advanced(by: 0)
    let cfg = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    _ = (table, first, cfg)
    return count
}

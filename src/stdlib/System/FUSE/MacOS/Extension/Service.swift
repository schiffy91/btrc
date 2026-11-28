import ExtensionFoundation
import FSKit

@main
struct UserspaceFileSystemExtension: UnaryFileSystemExtension {
    let fileSystem = BtrcFileSystem()
}

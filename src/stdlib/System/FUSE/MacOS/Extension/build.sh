#!/bin/sh
# Build the unsigned extension into a new output bundle.
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 /path/to/BtrcFSKit.appex" >&2; exit 2; }
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=$1
case "$out" in *.appex) ;; *) echo "expected an .appex output directory" >&2; exit 2 ;; esac
[ ! -e "$out" ] || { echo "output already exists: $out" >&2; exit 1; }
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
sdk=$(/usr/bin/xcrun --sdk macosx --show-sdk-path)
mkdir -p "$build/BtrcFSKit.appex/Contents/MacOS"
for arch in arm64 x86_64; do
    target="$arch-apple-macos15.4"
    /usr/bin/xcrun --sdk macosx clang -target "$target" -isysroot "$sdk" -std=c11 -Wall -Wextra -Werror -pedantic-errors -fobjc-arc -fblocks \
        -Wno-deprecated-declarations -c "$src/FileSystem.m" -o "$build/$arch.o"
    /usr/bin/xcrun --sdk macosx swiftc -sdk "$sdk" -target "$target" -parse-as-library -application-extension \
        -import-objc-header "$src/FileSystem.h" "$src/Service.swift" "$build/$arch.o" \
        -framework FSKit -framework ExtensionFoundation -o "$build/$arch"
done
/usr/bin/xcrun lipo -create "$build/arm64" "$build/x86_64" -output "$build/BtrcFSKit.appex/Contents/MacOS/BtrcFSKit"
cp "$src/Info.plist" "$build/BtrcFSKit.appex/Contents/Info.plist"
mkdir -p "$(dirname "$out")"
mv "$build/BtrcFSKit.appex" "$out"

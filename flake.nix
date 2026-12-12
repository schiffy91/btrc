{
  description = "btrc — a modern take on C";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-26.05-darwin";
  outputs = { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      # On Darwin, expose only the named gcc/g++/gcov tools so gcc-wrapper's
      # setup-hook and generic cc/c++ symlinks do not override stdenv's clang.
      darwinGcc = pkgs: pkgs.runCommand "gcc-named-${pkgs.gcc.version}" { } ''
        mkdir -p "$out/bin"
        ln -s "${pkgs.gcc}/bin/gcc" "$out/bin/gcc"
        ln -s "${pkgs.gcc}/bin/g++" "$out/bin/g++"
        if [ -e "${pkgs.gcc.cc}/bin/gcov" ]; then
          ln -s "${pkgs.gcc.cc}/bin/gcov" "$out/bin/gcov"
        fi
      '';
      # nixpkgs builds the AT-SPI bus launcher against NixOS's
      # /run/current-system dbus-daemon, which no container or other Linux
      # host has; this one spawns the store's dbus-daemon instead. It is not
      # told of a dbus-broker either: on a NixOS host that has one the launcher
      # starts it, and outside a systemd session it serves no accessibility bus.
      atSpiCore = pkgs: pkgs.at-spi2-core.overrideAttrs (old: {
        mesonFlags = map (flag:
          if lib.hasPrefix "-Ddbus_daemon=" flag then "-Ddbus_daemon=${pkgs.dbus}/bin/dbus-daemon" else flag
        ) (lib.filter (flag: !lib.hasPrefix "-Ddbus_broker=" flag) old.mesonFlags);
      });
      cfg = {
        name = "btrc";
        image = "btrc-devcontainer:latest";
        baseImage = "alpine:3.24.1@sha256:28bd5fe8b56d1bd048e5babf5b10710ebe0bae67db86916198a6eec434943f8b";
        nixInstallerVersion = "v3.21.5";
        nixInstallerSha256 = "c9368f4bbfbc78ace32bf018cb15534344b33c0161468deddbfcc8a04f7c9a01";
        runtime = "podman";
        machine = { memory = 24576; cpus = 6; disk = 40; };   # AGENTS.md host capacity: podman-machine-default
        workspace = "/workspace";
        user = { name = "dev"; uid = 1000; };
        extensions = [ "anthropic.claude-code" "ms-python.python" "jnoortheen.nix-ide" ];
        share = { ssh = true; git = true; gh = true; claude = true; };
        paths = { ssh = ".ssh"; gitconfig = ".gitconfig"; gh = ".config/gh"; claude = ".claude"; };
        claudeCode = { enable = true; version = "2.1.207"; };
        initialShellCmd = "echo make help && make help";
        packages = pkgs: with pkgs; [
          (python314.withPackages (ps: [
            ps.build ps.setuptools
            ps.pytest ps.pytest-xdist ps.pytest-cov ps.pygls ps.lsprotocol
          ] ++ lib.optionals stdenv.hostPlatform.isLinux [
            # AT-SPI tree dumps of a headless GUI session (.github/ci/headless-session.sh).
            ps.pyatspi ps.pygobject3
          ]))
            ruff zig gnumake git jq gh nodejs_22 nixd
            # naga validates generated WGSL in the GPU tests. wgpu-utils builds
            # the whole wgpu workspace; expose only its naga CLI, so its example
            # and xtask binaries stay off PATH and out of the container's bin.
            (runCommand "naga-${wgpu-utils.version}" { meta.mainProgram = "naga"; } ''
              mkdir -p "$out/bin"
              ln -s ${wgpu-utils}/bin/naga "$out/bin/naga"
            '')
            # spirv-val validates every SPIR-V module the emitters produce.
            spirv-tools
            # The HTTP TLS fixtures mint a per-run CA and leaf keys on the host
            # that serves them (docs/design/http-transport.md, Curl-free
            # endpoint and trust fixture plan). Pin an OpenSSL 3.x CLI ahead of
            # macOS's LibreSSL /usr/bin/openssl; only its bin output, the CLI.
            openssl.bin
          ] ++ pkgs.lib.optionals pkgs.stdenv.hostPlatform.isDarwin [
            # Keep Darwin's cc/c++/CC/CXX on clang; expose gcc/g++/gcov by name only.
            clang (darwinGcc pkgs)
            # Real SDKs the macOS-only native-interop proofs link through
            # pkg-config: the C++ owner proof (pugixml) and the owned-output
            # proof (sqlite3). Both suites skip off macOS before probing them.
            pugixml sqlite.dev
          ] ++ pkgs.lib.optionals pkgs.stdenv.hostPlatform.isLinux [
            gcc clang
            bubblewrap
            wayland.dev pkg-config            # Wayland test probes (WaylandInput.c etc.) and GPUConnection.c runtime dlopen
            openssh   # ssh-keygen: writes the key files the Library.Crypto driver reads back
            xvfb-run   # .github/ci/virtual-display.sh: CI's X display for legacy virtual-display callers
            # .github/ci/headless-session.sh: a private X (Xvfb) or Wayland
            # (labwc's headless backend) display inside its own session bus,
            # with the AT-SPI accessibility bus. On Wayland, a wlroots
            # compositor's virtual pointer and keyboard send real input.
            # fontconfig.bin, glib.bin, grim and wl-clipboard are CLI-only test
            # observers (fc-match, gdbus, compositor screenshots, clipboard),
            # with no headers or pkg-config files.
            xvfb dbus (atSpiCore pkgs) labwc wlr-randr fontconfig.bin glib.bin grim wl-clipboard
            # EGL, GLES and GBM headers and pkg-config files: the GPU shared-frame
            # producer (tests/native/gui/shared_frame_view/ProducerLinux.c)
            # allocates and draws through the machine's driver with them. The
            # libraries dispatch to the system's drivers at run time.
            libglvnd.dev libgbm
          ];
      };
      files = import ./nix { inherit cfg lib; };
      # CI's image: the same toolchain without Claude Code or its host
      # credential mirror, which no CI job uses.
      ciFiles = import ./nix {
        inherit lib;
        cfg = cfg // {
          # The CI image runs the embedded web package's GUI suites as well.
          devShell = ".#embedded-web";
          claudeCode = cfg.claudeCode // { enable = false; };
          share = cfg.share // { claude = false; };
          extensions = lib.remove "anthropic.claude-code" cfg.extensions;
        };
      };
      systems = [ "aarch64-darwin" "x86_64-darwin" "x86_64-linux" "aarch64-linux" ];
      eachSystem = fn: nixpkgs.lib.genAttrs systems (system: fn (import nixpkgs {
        inherit system;
        overlays = [ (final: prev: lib.optionalAttrs prev.stdenv.hostPlatform.isDarwin {
          # Apple's libffi-40 aborts while allocating trampolines on macOS 27.
          # Keep Python's build-time interpreters and cffi on the same upstream
          # library without rebuilding unrelated consumers such as LLVM.
          # https://github.com/NixOS/nixpkgs/issues/541367
          python314 = prev.python314.override (old: {
            self = final.python314;
            libffi = final.libffiReal;
            packageOverrides = lib.composeManyExtensions [
              (old.packageOverrides or (_: _: { }))
              (_pythonFinal: pythonPrev: {
                cffi = (pythonPrev.cffi.override { libffi = final.libffiReal; }).overrideAttrs (oldCffi: {
                  patches = (oldCffi.patches or [ ]) ++ [ ./nix/cffi-darwin-upstream-libffi.patch ];
                });
              })
              # Overriding the interpreter changes every package's hash, so no
              # Darwin Python package here is in cache.nixos.org. A hosted
              # runner whose Magic Nix Cache is throttled rebuilds the set
              # from source, upstream test suites included, and one of them
              # (pytest-timeout's pexpect case) failed macOS CI on 2026-10-17
              # and 2026-10-18. Skip those package checks: the packages are
              # uncached either way, and btrc's own tests are unaffected.
              (_pythonFinal: pythonPrev: {
                buildPythonPackage = args: pythonPrev.buildPythonPackage (
                  if builtins.isFunction args then
                    (finalAttrs: (args finalAttrs) // { doCheck = false; })
                  else
                    args // { doCheck = false; }
                );
              })
            ];
          });
        }) ];
      }));
      nativeHeaderEnvironment = pkgs: let
        isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
        linuxHeaders = pkgs.symlinkJoin {
          name = "btrc-native-sdk-headers";
          paths = [ (lib.getDev pkgs.stdenv.cc.libc) pkgs.linuxHeaders ];
        };
        linuxSysroot = pkgs.runCommand "btrc-native-sysroot" { } ''
          mkdir -p "$out/usr"
          ln -s ${linuxHeaders}/include "$out/usr/include"
        '';
      in {
        BTRC_NATIVE_HEADER_READER = "${self.packages.${pkgs.stdenv.hostPlatform.system}.btrc-native-header}/bin/btrc-native-header";
        # Java bindings read class files through their own reader, never
        # through the header reader (docs/design/native-interop-ownership.md 2.3).
        BTRC_JAVA_CLASS_READER = "${self.packages.${pkgs.stdenv.hostPlatform.system}.btrc-java-class-reader}/bin/btrc-java-class-reader";
        BTRC_NATIVE_SYSROOT = if isDarwin then "${pkgs.apple-sdk}/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk" else "${linuxSysroot}";
        BTRC_NATIVE_TARGET = if isDarwin then "${if pkgs.stdenv.hostPlatform.isAarch64 then "arm64" else "x86_64"}-apple-macosx${lib.versions.pad 3 pkgs.stdenv.hostPlatform.darwinMinVersion}"
          else "${if pkgs.stdenv.hostPlatform.isAarch64 then "aarch64" else "x86_64"}-unknown-linux-gnu";
      };
    in {
      apps = eachSystem (pkgs: let
        system = pkgs.stdenv.hostPlatform.system;
      in {
        btrc = {
          type = "app";
          program = "${self.packages.${system}.btrcpy}/bin/btrcpy";
        };
        btrcc = {
          type = "app";
          program = "${self.packages.${system}.btrcc}/bin/btrcc";
        };
        default = self.apps.${system}.btrc;
        btrc-lsp = {
          type = "app";
          program = "${self.packages.${system}.btrc-lsp}/bin/btrc-lsp";
        };
        btrc-format = {
          type = "app";
          program = "${self.packages.${system}.btrc-format}/bin/btrc-format";
        };
        btrcdoc = {
          type = "app";
          program = "${self.packages.${system}.btrcdoc}/bin/btrcdoc";
        };
        btrc-build = {
          type = "app";
          program = "${self.packages.${system}.btrc-build}/bin/btrc-build";
        };
        btrc-ui-preview = {
          type = "app";
          program = "${self.packages.${system}.btrc-ui-preview}/bin/btrc-ui-preview";
        };
        btrc-native-plan = {
          type = "app";
          program = "${self.packages.${system}.btrc-native-plan}/bin/btrc-native-plan";
        };
      });
      devShells = eachSystem (pkgs: let
        isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
        system = pkgs.stdenv.hostPlatform.system;
        nativeEnvironment = nativeHeaderEnvironment pkgs // lib.optionalAttrs isDarwin {
          # Keep the SDK reader and its compiler-context provider identical in
          # the development and release shells.
          BTRC_NATIVE_PROVIDER_CC = "${pkgs.llvmPackages_21.stdenv.cc}/bin/clang";
          BTRC_NATIVE_PROVIDER_CXX = "${pkgs.llvmPackages_21.stdenv.cc}/bin/clang++";
        };
        defaultShell = {
          # The test suite deliberately compiles strict C at -O0. Nixpkgs'
          # fortify setup diagnoses -O0 as a preprocessor warning, and -Werror
          # correctly promotes it. Release derivations retain their hardening;
          # only the interactive/test shell disables this incompatible pair.
          hardeningDisable = [ "fortify" "fortify3" ];
          # btrc-lsp on PATH: the VSCode extension launches the language server
          # via `nix develop <workspace> --command btrc-lsp`.
          packages = cfg.packages pkgs ++ [
            pkgs.pkg-config
            self.packages.${system}.btrc-gpu
            self.packages.${system}.btrc-format-shell
            self.packages.${system}.btrc-lsp
          ];
          # The Khronos validation layer the Vulkan driver tests enable
          # (tests/harness/gpu.py); not loaded otherwise.
          BTRC_VULKAN_LAYERS = "${pkgs.vulkan-validation-layers}/share/vulkan/explicit_layer.d";
        } // lib.optionalAttrs isDarwin {
          # The Vulkan backend's tests on a Mac: the loader the driver opens
          # (BTRC_VULKAN_LOADER) and MoltenVK as its implementation, which the
          # tests select through VK_DRIVER_FILES. Test tools only: Metal stays
          # the macOS backend.
          BTRC_VULKAN_LOADER = "${pkgs.vulkan-loader}/lib";
          BTRC_MOLTENVK_ICD = "${pkgs.moltenvk}/share/vulkan/icd.d/MoltenVK_icd.json";
        } // lib.optionalAttrs (!isDarwin) {
          # Mesa's software Vulkan driver (lavapipe) and the loader Library.GPU
          # dlopens. Only .github/ci/virtual-display.sh selects them, so a developer's
          # shell keeps its real GPU and CI's headless runner still gets an adapter.
          BTRC_LAVAPIPE_ICD = "${pkgs.mesa}/share/vulkan/icd.d/lvp_icd.${pkgs.stdenv.hostPlatform.uname.processor}.json";
          BTRC_VULKAN_LOADER = "${pkgs.vulkan-loader}/lib";
          # Linux GPU windows lazily dlopen libwayland-client.so.0 through
          # the Wayland provider so Vulkan receives real wl_display
          # and wl_surface objects on the same connection.
          BTRC_WAYLAND_CLIENT_LIB = "${pkgs.wayland}/lib";
          # Runtime loaders are reached through dlopen in consumer executables:
          # the Vulkan loader, libwayland-client, and libglvnd's libEGL and
          # libGLESv2, which the shared-frame capture's EGL route opens
          # (NixOS's /run/opengl-driver/lib holds only the vendor libraries).
          # NIX_LDFLAGS holds options for ld itself, so no -Wl, prefix.
          NIX_LDFLAGS = "-rpath /run/opengl-driver/lib -rpath ${pkgs.vulkan-loader}/lib -rpath ${pkgs.wayland}/lib -rpath ${pkgs.libglvnd}/lib";
          # On a virtual display the
          # host's own GPU vendor library has no screen to answer for.
          BTRC_MESA_EGL = "${pkgs.mesa}/share/glvnd/egl_vendor.d/50_mesa.json";
          # The fonts a private session has (.github/ci/headless-session.sh): one
          # family, the same on a desktop and in a container that has none, so
          # text has a size wherever the GUI tests run.
          BTRC_FONTS_CONFIG = "${pkgs.makeFontsConf { fontDirectories = [ pkgs.dejavu_fonts ]; }}";
          # .github/ci/headless-session.sh starts the AT-SPI bus from here; the
          # launcher is a libexec program, not on PATH.
          BTRC_ATSPI_LIBEXEC = "${atSpiCore pkgs}/libexec";
          # The AT-SPI and GLib typelibs pyatspi loads to dump a session's
          # accessibility tree; mkShell sets no typelib path of its own.
          GI_TYPELIB_PATH = lib.makeSearchPath "lib/girepository-1.0" [
            (lib.getLib (atSpiCore pkgs)) (lib.getLib pkgs.glib) (lib.getLib pkgs.gobject-introspection)
          ];
        } // nativeEnvironment;
        platforms = import ./nix/platforms.nix { inherit nixpkgs system lib; };
      in {
        default = pkgs.mkShell defaultShell;
        # Desktop programs hosting HotSpot and the checked-JNI test suite.
        jni = pkgs.mkShell (defaultShell // {
          packages = defaultShell.packages ++ [ self.packages.${system}.btrc-jni pkgs.jdk17_headless ];
        });
        # The default shell plus Emscripten from the pinned nixpkgs, for
        # web-wasm32 compiles and the live browser tests
        # (tests/harness/webgpu_browser.py), kept out of the default shell
        # and the CI image. emcc writes its library cache, so the hook seeds
        # a writable copy of the package's prebuilt cache once. Enter it with
        # a GC root:
        #   nix develop .#web --profile ~/.cache/btrc/gcroots/web
        web = pkgs.mkShell (defaultShell // {
          packages = defaultShell.packages ++ [ pkgs.emscripten ];
          shellHook = ''
            export EM_CACHE="''${XDG_CACHE_HOME:-$HOME/.cache}/btrc/emscripten/${builtins.baseNameOf pkgs.emscripten}"
            if [ ! -e "$EM_CACHE/sysroot/include/emscripten/version.h" ]; then
              mkdir -p "$EM_CACHE"
              cp -R ${pkgs.emscripten}/share/emscripten/cache/. "$EM_CACHE/"
              chmod -R u+w "$EM_CACHE"
            fi
          '';
        });
      } // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
        embedded-web = import ./nix/embedded-web-shell.nix { inherit pkgs defaultShell; };
      } // lib.optionalAttrs isDarwin {
        # The portable compiler, generator and bundle writer use Python's
        # standard library. Keep their toolchain and the native smoke-test CC,
        # without realizing pytest, LSP, GPU or editor development packages.
        macos-release = pkgs.mkShell ({
          inherit (defaultShell) hardeningDisable;
          packages = (with pkgs; [ python314 clang zig gnumake git ]) ++ [ (darwinGcc pkgs) ];
        } // nativeEnvironment);
      } // lib.optionalAttrs (system != "aarch64-linux") {
        # The default shell plus the Android SDK, NDK r29 and JDK 17
        # (nix/platforms.nix), kept out of the default shell and the CI image.
        # Google ships no aarch64-linux SDK host tools, so that system has none.
        # Enter it with a GC root, which Determinate Nix's collector otherwise
        # sweeps:
        #   nix develop .#platforms --profile ~/.cache/btrc/gcroots/platforms
        platforms = pkgs.mkShell (defaultShell // platforms.environment // {
          packages = defaultShell.packages ++ platforms.packages;
        });
      });
      packages = eachSystem (pkgs: let
        isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
        # What the reference compiler runs from. Every program a consumer builds
        # with btrcpy has this source among its inputs, so nothing the compiler
        # does not import belongs here: with the language server in it, an
        # editor-only commit rebuilt every program of every consumer.
        # src/runtime/gpu: the driver header that GPU bindings and generated
        # GPU C include, which stdlib headers reach relative to the runtime.
        compilerPrefixes = [
          "src/compiler/python/"
          "src/language/"
          "src/runtime/core/"
          "src/runtime/gpu/"
          "src/runtime/windows-win32/"
          "src/stdlib/"
        ];
        runtimePrefixes = compilerPrefixes ++ [ "src/devex/formatter/" "src/devex/lsp/" ];
        sourceSubset = { prefixes, files ? [ ], excludedPrefixes ? [ ] }:
          lib.cleanSourceWith {
            src = ./.;
            filter = path: type:
              let
                relativePath = lib.removePrefix "${toString ./.}/" (toString path);
                relativePrefix = lib.optionalString (relativePath != "") "${relativePath}/";
                pathPrefix = if type == "directory" then relativePrefix else relativePath;
                needed = lib.any (prefix: lib.hasPrefix prefix pathPrefix) prefixes
                  || lib.elem relativePath files;
                parent = type == "directory"
                  && lib.any (prefix: lib.hasPrefix relativePrefix prefix) (prefixes ++ files);
                derived = lib.any (prefix: lib.hasPrefix prefix pathPrefix) excludedPrefixes
                  || lib.hasInfix "/__pycache__/" pathPrefix
                  || lib.hasInfix "/.pytest_cache/" pathPrefix
                  || lib.hasInfix "/.venv/" pathPrefix
                  || (lib.hasInfix "/build/" pathPrefix && !lib.hasPrefix "src/devex/build/" pathPrefix)
                  || lib.hasInfix "/node_modules/" pathPrefix
                  || lib.hasSuffix "/.DS_Store" relativePath
                  || lib.any (suffix: lib.hasSuffix suffix relativePath) [
                    ".a" ".o" ".pyc" ".pyo" ".vsix"
                  ];
              in (needed || parent) && !derived;
          };
        compilerSource = sourceSubset {
          prefixes = compilerPrefixes;
          excludedPrefixes = [ ];
        };
        runtimeSource = sourceSubset {
          prefixes = runtimePrefixes;
          excludedPrefixes = [ ];
        };
        selfhostCompilerSource = sourceSubset {
          prefixes = [
            "src/compiler/btrc/"
            "src/language/"
            "src/runtime/core/"
            "src/runtime/windows-win32/"
            "src/stdlib/"
          ];
          excludedPrefixes = [ ];
        };
        selfhostBundleSource = sourceSubset {
          prefixes = [
            "src/language/"
            "src/runtime/core/"
            "src/runtime/gpu/"
            "src/runtime/windows-win32/"
            "src/stdlib/"
          ];
          files = [ "LICENSE" ];
          excludedPrefixes = [ ];
        };
        # The driver front and the backend sources libbtrc_gpu is built from:
        # the front includes the default-backend table generated into
        # src/runtime/core, and each backend is one translation unit under
        # src/stdlib/GPU (docs/design/gpu-native.md, section 5.1).
        gpuRuntimeSource = sourceSubset {
          prefixes = [
            "src/runtime/core/"
            "src/runtime/gpu/"
            "src/stdlib/GPU/"
          ];
          excludedPrefixes = [ ];
        };
        # Exactly the import closure of src/runtime/link_plan/native_plan.py,
        # its lazy imports and the package initializers they execute included.
        # The adapter imports the header reader's owner while it keys cached
        # objects, so a missing module fails only builds that pass --object-cache.
        # test_flake_installs_adapter_and_runs_native_plan_check recomputes it.
        nativePlanSource = sourceSubset {
          # TargetToolchain force-includes the Windows compatibility overlay
          # into every windows-gnu unit it cross-builds, and RuntimeObjects
          # reads the runtime manifest's separately compiled objects and
          # builds their C sources.
          # It also ships src/runtime/gpu, so generated GPU C built through the
          # packaged plan finds btrc_gpu_driver.h.
          prefixes = [ "src/runtime/core/" "src/runtime/gpu/" "src/runtime/windows-win32/" "src/runtime/windows-posix/" ];
          files = [
            "src/runtime/link_plan/native_plan.py"
            "src/runtime/link_plan/daemon_supervisor.py"
            "src/runtime/link_plan/hot_units.py"
            "src/runtime/link_plan/windows_resources.py"
            "src/compiler/python/__init__.py"
            "src/compiler/python/abi/__init__.py"
            "src/compiler/python/abi/declarations.py"
            "src/compiler/python/abi/generated.py"
            "src/compiler/python/abi/hosted.py"
            "src/compiler/python/abi/native_generated.py"
            "src/compiler/python/artifacts/__init__.py"
            "src/compiler/python/artifacts/cache.py"
            "src/compiler/python/artifacts/package_archive.py"
            "src/compiler/python/artifacts/publication.py"
            "src/compiler/python/frontend/__init__.py"
            "src/compiler/python/frontend/native/__init__.py"
            "src/compiler/python/frontend/native/c.py"
            "src/compiler/python/frontend/native/callbacks.py"
            "src/compiler/python/frontend/native/com.py"
            "src/compiler/python/frontend/native/cpp.py"
            "src/compiler/python/frontend/native/java.py"
            "src/compiler/python/frontend/native/models.py"
            "src/compiler/python/frontend/native/objc.py"
            "src/compiler/python/frontend/native/state.py"
            "src/compiler/python/frontend/native/types.py"
            "src/compiler/python/frontend/native_imports.py"
            "src/compiler/python/frontend/packages.py"
            "src/compiler/python/syntax/__init__.py"
            "src/compiler/python/syntax/ast/__init__.py"
            "src/compiler/python/syntax/ast/generated.py"
            "src/compiler/python/syntax/grammar.py"
          ];
          excludedPrefixes = [ ];
        };
        formatterSource = sourceSubset {
          # The Python reference formatter and what it imports: its engine reads a file's conditionals with the
          # frontend's source reader, which brings the ABI tables with it. The dev shell's btrc-format falls
          # back to it, and it runs there from any folder, where a module left out of this list cannot be found.
          prefixes = [
            "src/compiler/python/abi/"
            "src/compiler/python/frontend/"
            "src/compiler/python/lexer/"
            "src/compiler/python/parser/"
            "src/compiler/python/syntax/"
            "src/devex/formatter/"
            "src/language/"
          ];
          files = [ "src/devex/__init__.py" ];
          excludedPrefixes = [ ];
        };
        extensionVersion = (builtins.fromJSON (builtins.readFile ./src/devex/vscode/package.json)).version;
        extensionSource = sourceSubset {
          prefixes = runtimePrefixes ++ [
            "src/devex/debug/"
            "src/devex/vscode/"
            "src/runtime/link_plan/"
            "src/runtime/windows-posix/"
          ];
          files = [ "LICENSE" "flake.lock" "src/devex/__init__.py" ];
          excludedPrefixes = [ ];
        };
        lspPython = pkgs.python314.withPackages (ps: [ ps.pygls ps.lsprotocol ]);
        btrcpy = pkgs.writeShellApplication {
          name = "btrcpy";
          # Git-backed btrc.toml dependencies are a production compiler feature;
          # the installed app must not rely on an ambient host Git executable.
          runtimeInputs = [ pkgs.python314 pkgs.git ];
          text = ''
            export PYTHONPATH="${compilerSource}''${PYTHONPATH:+:$PYTHONPATH}"
            ${lib.concatStringsSep "\n" (lib.mapAttrsToList (name: value:
              ''export ${name}="''${${name}-${value}}"''
            ) (nativeHeaderEnvironment pkgs))}
            exec ${pkgs.python314}/bin/python3 -m src.compiler.python.main "$@"
          '';
        };
        btrccExecutable = pkgs.stdenv.mkDerivation {
          pname = "btrcc-binary";
          version = "0";
          src = selfhostCompilerSource;
          strictDeps = true;
          nativeBuildInputs = [ btrcpy ];
          buildPhase = ''
            runHook preBuild
            export BTRC_STATE_DIR="$TMPDIR/btrc-state"
            export BTRC_CACHE_DIR="$TMPDIR/btrc-cache"
            btrcpy --strict-imports --no-cache \
              --target ${if isDarwin then "macos" else "linux"}-${if pkgs.stdenv.hostPlatform.isAarch64 then "arm64" else "x64"} \
              src/compiler/btrc/${if isDarwin then "cli/MacOSMain.btrc" else "BtrccMain.btrc"} -o btrcc.c
            $CC -std=c11 -Wall -Wextra -Werror -pedantic -DBTRC_SINGLE_THREADED=1 -DBTRC_BATCH_FAST_RUNTIME=1 -O2 \
              btrcc.c -o btrcc -lm -lpthread
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            mkdir -p "$out/bin"
            install -m 0755 btrcc "$out/bin/btrcc"
            runHook postInstall
          '';
        };
        btrcc = pkgs.stdenvNoCC.mkDerivation {
          pname = "btrcc";
          version = "0";
          src = selfhostBundleSource;
          strictDeps = true;
          dontBuild = true;
          nativeBuildInputs = [ pkgs.makeWrapper ];
          installPhase = ''
            runHook preInstall
            mkdir -p "$out/bin" "$out/share/btrc/language"
            install -m 0755 ${btrccExecutable}/bin/btrcc "$out/bin/btrcc"
            install -m 0644 src/language/grammar.ebnf \
              "$out/share/btrc/language/grammar.ebnf"
            cp -R src/stdlib "$out/share/btrc/stdlib"
            mkdir -p "$out/share/btrc/runtime"
            cp -R src/runtime/core "$out/share/btrc/runtime/core"
            cp -R src/runtime/gpu "$out/share/btrc/runtime/gpu"
            cp -R src/runtime/windows-win32 "$out/share/btrc/runtime/windows-win32"
            wrapProgram "$out/bin/btrcc" \
              --set-default BTRC_HOME "$out/share/btrc" \
              ${lib.concatStringsSep " " (lib.mapAttrsToList (name: value:
                "--set-default ${name} ${lib.escapeShellArg value}"
              ) (nativeHeaderEnvironment pkgs))}
            runHook postInstall
          '';
        };
        gpuLinkFlags = if isDarwin
          then " -framework Metal -framework MetalPerformanceShaders -framework QuartzCore -framework CoreGraphics -framework Foundation"
          else " -ldl -Wl,-rpath,/run/opengl-driver/lib -Wl,-rpath,${pkgs.vulkan-loader}/lib -Wl,-rpath,${pkgs.wayland}/lib";
        gpuPkgConfig = pkgs.writeText "btrc-gpu.pc.in" ''
          prefix=@out@
          libdir=''${prefix}/lib
          includedir=''${prefix}/include

          Name: btrc-gpu
          Description: BTRC GPU driver front and the platform's backends
          Version: 0
          Cflags: -I''${includedir}
          Libs: -L''${libdir} -lbtrc_gpu -pthread${gpuLinkFlags}
        '';
        btrcGpu = pkgs.stdenv.mkDerivation {
          pname = "btrc-gpu";
          version = "0";
          src = gpuRuntimeSource;
          strictDeps = true;
          buildPhase = ''
            runHook preBuild
            strict="-std=c11 -pedantic-errors -Wall -Wextra -Werror -O2 -pthread -Isrc/runtime/gpu -Isrc/runtime/core"
            $CC $strict -c src/runtime/gpu/btrc_gpu.c -o btrc_gpu.o
            $CC $strict -c src/runtime/gpu/btrc_gpu_spirv_fuse.c -o btrc_gpu_spirv_fuse.o
            objects="btrc_gpu.o btrc_gpu_spirv_fuse.o"
            ${if isDarwin then ''
              $CC $strict -x objective-c -c src/stdlib/GPU/Metal/MetalDriver.m -o metal_driver.o
              objects="$objects metal_driver.o"
            '' else ''
              $CC $strict -c src/stdlib/GPU/Vulkan/VulkanDriver.c -o vulkan_driver.o
              objects="$objects vulkan_driver.o"
              $CC $strict -c src/stdlib/GPU/Cuda/CudaDriver.c -o cuda_driver.o
              objects="$objects cuda_driver.o"
            ''}
            $AR rcs libbtrc_gpu.a $objects
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            licenseRoot="$out/share/licenses/btrc"
            mkdir -p \
              "$out/include" \
              "$out/lib/pkgconfig" \
              "$licenseRoot/third-party/vulkan-headers"
            install -m 0644 src/runtime/gpu/btrc_gpu_driver.h "$out/include/"
            install -m 0644 libbtrc_gpu.a "$out/lib/"
            install -m 0644 ${./LICENSE} "$licenseRoot/LICENSE"
            install -m 0644 src/stdlib/GPU/Vulkan/khronos/KHRONOS-LICENSE.txt \
              "$licenseRoot/third-party/vulkan-headers/LICENSE"
            substitute ${gpuPkgConfig} "$out/lib/pkgconfig/btrc-gpu.pc" \
              --replace-fail @out@ "$out"
            runHook postInstall
          '';
        };
        btrc-lsp = pkgs.writeShellApplication {
          name = "btrc-lsp";
          # LSP composition resolves the same locked Git dependencies as the
          # CLI, including inside minimal editor launch environments.
          runtimeInputs = [ lspPython pkgs.git ];
          text = ''
            export PYTHONPATH="${runtimeSource}''${PYTHONPATH:+:$PYTHONPATH}"
            ${lib.concatStringsSep "\n" (lib.mapAttrsToList (name: value:
              ''export ${name}="''${${name}-${value}}"''
            ) (nativeHeaderEnvironment pkgs))}
            exec python3 -m src.devex.lsp "$@"
          '';
        };
        # btrc-format is a btrc program (src/devex/format) that reads sources with the self-hosted
        # compiler's lexer, parser and conditional-directive rules, so its source is the formatter, those
        # compiler modules and the stdlib. The reference compiler writes its C and its link plan, as for
        # btrcdoc. The compile flags are the ones btrcc is built with: the single-threaded batch string
        # runtime, which suits a program that forks its workers, formats and exits. It reads the grammar at
        # run time from share/btrc beside its bin directory, as btrcc does.
        formatToolSource = sourceSubset {
          prefixes = [
            "src/compiler/btrc/frontend/"
            "src/compiler/btrc/generated/"
            "src/compiler/btrc/lexer/"
            "src/compiler/btrc/parser/"
            "src/compiler/btrc/syntax/"
            "src/devex/format/"
            "src/language/"
            "src/runtime/core/"
            "src/runtime/windows-win32/"
            "src/stdlib/"
          ];
          excludedPrefixes = [ ];
        };
        btrc-format = pkgs.stdenv.mkDerivation {
          pname = "btrc-format";
          version = "0";
          src = formatToolSource;
          strictDeps = true;
          nativeBuildInputs = [ btrcpy nativePlan ];
          buildPhase = ''
            runHook preBuild
            export BTRC_STATE_DIR="$TMPDIR/btrc-state"
            export BTRC_CACHE_DIR="$TMPDIR/btrc-cache"
            mkdir -p -m 0700 "$BTRC_STATE_DIR" "$BTRC_CACHE_DIR"
            btrcpy --strict-imports --no-cache --emit-link-plan btrc-format.plan.json \
              src/devex/format/Main.btrc -o btrc-format.c
            btrc-native-plan --compile-flag=-DBTRC_SINGLE_THREADED=1 --compile-flag=-DBTRC_BATCH_FAST_RUNTIME=1 \
              --compile-flag=-O2 --plan btrc-format.plan.json --generated-c btrc-format.c --output btrc-format
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            install -D -m 0755 btrc-format "$out/bin/btrc-format"
            install -D -m 0644 src/language/grammar.ebnf "$out/share/btrc/language/grammar.ebnf"
            runHook postInstall
          '';
        };
        # The dev shell's btrc-format. The packaged formatter is compiled from the stdlib and the compiler's
        # front end, so a shell that carried it would spend a minute rebuilding it before the first command
        # after an edit to either. This runs the checkout's own build of it (build/format/bin/btrc-format,
        # which `make format` and `make format-check` keep current) while that is newer than the formatter
        # and the compiler modules it reads sources with, and the Python reference otherwise. Both print the
        # same bytes for sources that parse (tests/unit/formatter/test_compiled_parity.py).
        btrc-format-shell = pkgs.writeShellApplication {
          name = "btrc-format";
          runtimeInputs = [ pkgs.git pkgs.findutils ];
          text = ''
            root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
            built="$root/build/format/bin/btrc-format"
            if [ -n "$root" ] && [ -x "$built" ] && [ -f "$root/src/devex/format/Main.btrc" ]; then
              stale="$(find "$root/src/devex/format" "$root/src/compiler/btrc/frontend" "$root/src/compiler/btrc/generated" \
                "$root/src/compiler/btrc/lexer" "$root/src/compiler/btrc/parser" "$root/src/compiler/btrc/syntax" \
                -type f -newer "$built" -print -quit)"
              if [ -z "$stale" ]; then
                exec "$built" "$@"
              fi
              echo "btrc-format: $built is older than $stale; using the Python reference (make format-check rebuilds it)" >&2
            fi
            export PYTHONPATH="${formatterSource}''${PYTHONPATH:+:$PYTHONPATH}"
            exec ${pkgs.python314}/bin/python3 -m src.devex.formatter "$@"
          '';
        };
        nativePlan = pkgs.writeShellApplication {
          name = "btrc-native-plan";
          runtimeInputs = [ pkgs.python314 pkgs.stdenv.cc pkgs.pkg-config ];
          text = ''
            export PYTHONPATH="${nativePlanSource}"
            exec ${pkgs.python314}/bin/python3 -P -m src.runtime.link_plan.native_plan "$@"
          '';
        };
        nativeHeaderReader = pkgs.llvmPackages_21.stdenv.mkDerivation {
          pname = "btrc-native-header";
          version = "0";
          src = ./src/compiler/native_readers/NativeHeaderReader.cpp;
          dontUnpack = true;
          nativeBuildInputs = [ pkgs.makeWrapper ];
          buildInputs = with pkgs.llvmPackages_21; [ libclang llvm ];
          buildPhase = ''
            runHook preBuild
            $CXX -std=c++17 -Wall -Wextra -Werror \
              -DBTRC_NATIVE_CLANG_DRIVER='"${pkgs.llvmPackages_21.stdenv.cc}/bin/clang"' \
              -DBTRC_NATIVE_CLANGXX_DRIVER='"${pkgs.llvmPackages_21.stdenv.cc}/bin/clang++"' \
              -DBTRC_NATIVE_CLANG_COMPILER='"${pkgs.llvmPackages_21.stdenv.cc.cc}/bin/clang"' \
              -DBTRC_NATIVE_CLANGXX_COMPILER='"${pkgs.llvmPackages_21.stdenv.cc.cc}/bin/clang++"' \
              "$src" -lclang-cpp -lLLVM -o btrc-native-header
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            mkdir -p "$out/bin"
            install -m755 btrc-native-header "$out/bin/"
            wrapProgram "$out/bin/btrc-native-header" --prefix PATH : ${lib.makeBinPath [ pkgs.pkg-config ]}
            runHook postInstall
          '';
        };
        # The Java class-file reader: strict C11 and zlib, which inflates jar
        # entries. It needs no JVM and no LLVM.
        javaClassReader = pkgs.stdenv.mkDerivation {
          pname = "btrc-java-class-reader";
          version = "0";
          src = ./src/compiler/native_readers/JavaClassReader.c;
          dontUnpack = true;
          buildInputs = [ pkgs.zlib ];
          buildPhase = ''
            runHook preBuild
            $CC -std=c11 -pedantic-errors -Wall -Wextra -Werror -O2 "$src" -lz -o btrc-java-class-reader
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            install -Dm755 btrc-java-class-reader "$out/bin/btrc-java-class-reader"
            runHook postInstall
          '';
        };
        # JNI headers and HotSpot for the optional JavaHost package: its JNI.h
        # binding and runtime source compile against this, and its tests create
        # a VM under -Xcheck:jni. Android reads jni.h from the NDK sysroot and
        # links no VM. Only JavaHost consumers and desktop JNI tests select this.
        javaNativeInterface = let
          jdk = pkgs.jdk17_headless;
          platform = if isDarwin then "darwin" else "linux";
        in pkgs.writeTextDir "lib/pkgconfig/btrc-jni.pc" ''
          Name: btrc-jni
          Description: JNI headers and the HotSpot VM for btrc host-JVM programs
          Version: ${jdk.version}
          Cflags: -I${jdk.home}/include -I${jdk.home}/include/${platform}
          Libs: -L${jdk.home}/lib/server -Wl,-rpath,${jdk.home}/lib/server -ljvm
        '';
        # btrcdoc is a btrc program (src/devex/docgen): the reference compiler
        # writes its C and its link plan, and the native plan builds them, as for
        # any package. Its doctests spawn a compiler, so the wrapper names the
        # reference compiler and the native plan this flake built unless the
        # caller chooses others (docs/design/doc-comments.md).
        docgenSource = sourceSubset {
          prefixes = [
            "src/devex/docgen/"
            "src/language/"
            "src/runtime/core/"
            "src/runtime/windows-win32/"
            "src/stdlib/"
          ];
          excludedPrefixes = [ ];
        };
        btrcdoc = pkgs.stdenv.mkDerivation {
          pname = "btrcdoc";
          version = "0";
          src = docgenSource;
          strictDeps = true;
          nativeBuildInputs = [ btrcpy nativePlan pkgs.makeWrapper ];
          buildPhase = ''
            runHook preBuild
            export BTRC_STATE_DIR="$TMPDIR/btrc-state"
            export BTRC_CACHE_DIR="$TMPDIR/btrc-cache"
            btrcpy --strict-imports --no-cache --emit-link-plan btrcdoc.plan.json \
              src/devex/docgen/BtrcdocMain.btrc -o btrcdoc.c
            btrc-native-plan --plan btrcdoc.plan.json --generated-c btrcdoc.c --output btrcdoc
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            install -D -m 0755 btrcdoc "$out/bin/btrcdoc"
            wrapProgram "$out/bin/btrcdoc" \
              --set-default BTRCDOC_COMPILER ${btrcpy}/bin/btrcpy \
              --set-default BTRCDOC_NATIVE_PLAN ${nativePlan}/bin/btrc-native-plan
            runHook postInstall
          '';
        };
        buildToolSource = sourceSubset {
          prefixes = [
            "src/devex/build/"
            "src/language/"
            "src/runtime/core/"
            "src/runtime/windows-win32/"
            "src/stdlib/"
          ];
          excludedPrefixes = [ ];
        };
        btrc-build = pkgs.stdenv.mkDerivation {
          pname = "btrc-build";
          version = "0";
          src = buildToolSource;
          strictDeps = true;
          nativeBuildInputs = [ btrcpy nativePlan pkgs.makeWrapper ];
          buildPhase = ''
            runHook preBuild
            export BTRC_STATE_DIR="$TMPDIR/btrc-state"
            export BTRC_CACHE_DIR="$TMPDIR/btrc-cache"
            mkdir -p -m 0700 "$BTRC_STATE_DIR" "$BTRC_CACHE_DIR"
            btrcpy --strict-imports --no-cache --emit-link-plan btrc-build.plan.json \
              src/devex/build/Main.btrc -o btrc-build.c
            btrc-native-plan --plan btrc-build.plan.json --generated-c btrc-build.c --output btrc-build
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            install -D -m 0755 btrc-build "$out/bin/btrc-build"
            wrapProgram "$out/bin/btrc-build" \
              --prefix PATH : ${lib.makeBinPath [ btrcc btrcpy nativePlan btrc-format ]}
            runHook postInstall
          '';
        };
        uiPreviewSource = sourceSubset {
          prefixes = [
            "src/devex/ui_preview/"
            "src/language/"
            "src/runtime/core/"
            "src/runtime/windows-win32/"
            "src/stdlib/"
          ];
          excludedPrefixes = [ ];
        };
        btrc-ui-preview = pkgs.stdenv.mkDerivation {
          pname = "btrc-ui-preview";
          version = "0";
          src = uiPreviewSource;
          strictDeps = true;
          nativeBuildInputs = [ btrcpy nativePlan ];
          buildPhase = ''
            runHook preBuild
            export BTRC_STATE_DIR="$TMPDIR/btrc-state"
            export BTRC_CACHE_DIR="$TMPDIR/btrc-cache"
            mkdir -p -m 0700 "$BTRC_STATE_DIR" "$BTRC_CACHE_DIR"
            btrcpy --strict-imports --no-cache --emit-link-plan btrc-ui-preview.plan.json \
              src/devex/ui_preview/Main.btrc -o btrc-ui-preview.c
            btrc-native-plan --plan btrc-ui-preview.plan.json --generated-c btrc-ui-preview.c --output btrc-ui-preview
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            install -D -m 0755 btrc-ui-preview "$out/bin/btrc-ui-preview"
            runHook postInstall
          '';
        };
        btrc = pkgs.symlinkJoin {
          name = "btrc-tools";
          paths = [ btrcpy btrcc btrc-format btrcdoc btrc-build btrc-ui-preview nativePlan ];
        };
        devcontainerFiles = name: generated: pkgs.linkFarm name
          (lib.mapAttrsToList (name: content: {
            inherit name;
            path = pkgs.writeTextFile {
              inherit name;
              text = content;
              executable = lib.hasSuffix ".sh" name;
            };
          }) generated);
        btrc-vscode = pkgs.buildNpmPackage {
          pname = "vscode-extension-btrc";
          version = extensionVersion;
          src = extensionSource;
          sourceRoot = "source/src/devex/vscode";
          npmDepsHash = "sha256-g9fs0c0LCg+Dohj66C9IA4Q6gsWFocDCzRpWTLHSH+8=";
          npmInstallFlags = [ "--ignore-scripts" ];
          npmRebuildFlags = [ "--ignore-scripts" ];
          nodejs = pkgs.nodejs_22;
          nativeBuildInputs = [ pkgs.esbuild lspPython ];
          buildPhase = ''
            runHook preBuild
            bundle_root="$TMPDIR/btrc-vscode-bundle"
            BTRC_PACKAGING_OUTPUT_ROOT="$bundle_root" node packaging/prepare.js
            cp -R node_modules "$bundle_root/node_modules"
            cd "$bundle_root"
            npm run typecheck
            npm run compile
            runHook postBuild
          '';
          installPhase = ''
            runHook preInstall
            extension="$out/share/vscode/extensions/btrc-dev.btrc"
            mkdir -p "$extension"
            cp package.json LICENSE "$extension"/
            cp -R assets config out server "$extension"/
            runHook postInstall
          '';
          passthru = {
            vscodeExtPublisher = "btrc-dev";
            vscodeExtName = "btrc";
            vscodeExtUniqueId = "btrc-dev.btrc";
          };
        };
      in {
        inherit btrcpy btrcc btrc-format btrc-format-shell btrc-lsp btrcdoc btrc-build btrc-ui-preview;
        btrc-gpu = btrcGpu;
        btrc-native-plan = nativePlan;
        btrc-native-header = nativeHeaderReader;
        btrc-java-class-reader = javaClassReader;
        btrc-jni = javaNativeInterface;
        btrc-vscode-extension = btrc-vscode;
        inherit btrc;
        default = btrc;
        # nix build .#devcontainer (or .#devcontainer-ci) generates .devcontainer/.
        devcontainer = devcontainerFiles "${cfg.name}-devcontainer" files;
        devcontainer-ci = devcontainerFiles "${cfg.name}-devcontainer-ci" ciFiles;
      });
      # What another repository builds and tests its BTRC programs with. Each
      # function takes that repository's `pkgs` first; the compiler and the
      # native plan builder are this flake's, for the system that builds.
      lib = {
        # buildPackage pkgs { name; src; programs; buildInputs; runtimeInputs;
        #   linkFlags; linkPlan; nativeBuildInputs; env; wrapperArgs; postInstall; }
        buildPackage = pkgs: self.lib.buildPackageWith { inherit pkgs; };
        # The same builder with another compiler; `btrc-native-plan = null`
        # builds without a link plan unless a call says `linkPlan = true`.
        buildPackageWith = {
          pkgs,
          btrcpy ? self.packages.${pkgs.stdenv.buildPlatform.system}.btrcpy,
          btrc-native-plan ? self.packages.${pkgs.stdenv.buildPlatform.system}.btrc-native-plan,
        }: import ./nix/lib/build-package.nix { inherit pkgs btrcpy btrc-native-plan; };
        # sources { lib } root entry: the files a program is built from, as a fileset.
        sources = import ./nix/lib/sources.nix;
        # The test library as a package directory, and a source tree with it inside:
        # withTestkit pkgs { name; src; at ? "testkit"; }
        testkit = ./src/devex/testkit;
        withTestkit = pkgs: import ./nix/lib/with-testkit.nix { inherit pkgs; };
        # vmTest pkgs { name; nodes; scenario; extraFiles; settings; graphical; }
        vmTest = pkgs: import ./nix/lib/vm-test.nix {
          inherit pkgs;
          buildPackage = self.lib.buildPackage pkgs;
          withTestkit = self.lib.withTestkit pkgs;
        };
      };
      checks = eachSystem (pkgs: let
        system = pkgs.stdenv.hostPlatform.system;
        nativeTarget = {
          aarch64-darwin = "macos-arm64";
          x86_64-darwin = "macos-x64";
          x86_64-linux = "linux-x64";
          aarch64-linux = "linux-arm64";
        }.${system};
      in {
        gpu-runtime-package = pkgs.runCommand "btrc-gpu-runtime-package-check" {
          nativeBuildInputs = [
            pkgs.pkg-config
            pkgs.stdenv.cc
          ];
          buildInputs = [ self.packages.${system}.btrc-gpu ];
        } ''
          pkg-config --validate btrc-gpu
          gpuLicenseRoot=${self.packages.${system}.btrc-gpu}/share/licenses/btrc
          cmp ${./LICENSE} "$gpuLicenseRoot/LICENSE"
          cmp ${./src/stdlib/GPU/Vulkan/khronos/KHRONOS-LICENSE.txt} \
            "$gpuLicenseRoot/third-party/vulkan-headers/LICENSE"
          # Links the front and its backends; needs no device.
          printf '%s\n' \
            '#include <btrc_gpu_driver.h>' \
            'int main(void) {' \
            '  return btrc_gpu_format_texel_size(BTRC_GPU_FORMAT_RGBA8_UNORM) == 4u ? 0 : 1;' \
            '}' > smoke.c
          cc -std=c11 -pedantic-errors -Wall -Wextra -Werror \
            $(pkg-config --cflags btrc-gpu) smoke.c \
            $(pkg-config --libs btrc-gpu) -lm -pthread -o smoke
          ./smoke
          mkdir -p "$out"
          cp smoke "$out/"
        '';
        native-package-plan = pkgs.runCommand "btrc-native-package-plan-check" {
          nativeBuildInputs = [
            pkgs.gnumake
            pkgs.jq
            pkgs.stdenv.cc
            self.packages.${system}.btrcc
            self.packages.${system}.btrcpy
            self.packages.${system}.btrc-native-plan
          ];
        } ''
          # The sandbox's HOME is read-only; both compilers publish generations
          # through a state directory, as the btrcc derivation does.
          export BTRC_STATE_DIR="$TMPDIR/btrc-state"
          export BTRC_CACHE_DIR="$TMPDIR/btrc-cache"
          mkdir source
          cp -R ${./tests/fixtures/native-package}/. source/
          chmod -R u+w source
          make -C source run \
            TARGET=${nativeTarget} \
            BTRCPY=${self.packages.${system}.btrcpy}/bin/btrcpy \
            NATIVE_PLAN=${self.packages.${system}.btrc-native-plan}/bin/btrc-native-plan \
            CC=cc CXX=c++ PKG_CONFIG=pkg-config
          (
            cd source
            ${self.packages.${system}.btrcc}/bin/btrcc \
              --no-stdlib --strict-imports --target ${nativeTarget} \
              --emit-link-plan build/native-package.selfhost.link.json \
              src/Main.btrc > build/native-package.selfhost.c
            cmp \
              build/native-package.link.json \
              build/native-package.selfhost.link.json
            ${self.packages.${system}.btrc-native-plan}/bin/btrc-native-plan \
              --plan build/native-package.selfhost.link.json \
              --generated-c build/native-package.selfhost.c \
              --output build/native-package.selfhost \
              --cc cc --cxx c++ --pkg-config pkg-config
            ./build/native-package.selfhost
            # Cached objects are keyed through modules the plain build never
            # imports; the second build must reuse every translation unit.
            for run in 1 2; do
              ${self.packages.${system}.btrc-native-plan}/bin/btrc-native-plan \
                --plan build/native-package.link.json \
                --generated-c build/native-package.c \
                --output build/native-package.cached \
                --object-cache build/objects \
                --report-json "build/native-package.cached-$run.json" \
                --cc cc --cxx c++ --pkg-config pkg-config
              ./build/native-package.cached
            done
            jq -e '.reused_units == 0 and .compiled_units == (.units | length)' \
              build/native-package.cached-1.json
            jq -e '.compiled_units == 0 and .reused_units == (.units | length)' \
              build/native-package.cached-2.json
          )
          mkdir -p "$out"
          cp source/build/native-package*.link.json "$out/"
        '';
        # lib.buildPackage and lib.sources: a program whose manifest names a
        # pkg-config dependency is built from the files it imports, and runs.
        build-package = let
          program = self.lib.buildPackage pkgs {
            name = "btrc-build-package-check";
            src = lib.fileset.toSource {
              root = ./tests/native/build_package;
              fileset = self.lib.sources { inherit lib; } ./tests/native/build_package "Main.btrc";
            };
            programs.checksum = "Main.btrc";
            buildInputs = [ pkgs.zlib ];
          };
        in pkgs.runCommand "btrc-build-package-check" { passthru = { inherit program; }; } ''
          test "$(${program}/bin/checksum)" = "PASS: zlib through pkg-config"
          mkdir -p "$out"
        '';
        # The packaged formatter finds its grammar beside itself: run from a folder that holds nothing else,
        # it formats a file, in this process and in forked workers. The dev shell's launcher falls back to
        # the Python reference there, which must carry every module it imports.
        formatter-starts = pkgs.runCommand "btrc-formatter-starts-check" { } ''
          printf 'int main() {\n\treturn 0;\n}\n' > probe.btrc
          ${self.packages.${system}.btrc-format}/bin/btrc-format write probe.btrc
          ${self.packages.${system}.btrc-format}/bin/btrc-format check probe.btrc
          test "$(cat probe.btrc)" = 'int main() { return 0; }'
          mkdir many
          for index in $(seq 1 40); do printf 'int main() {\n\treturn 0;\n}\n' > "many/probe$index.btrc"; done
          ${self.packages.${system}.btrc-format}/bin/btrc-format write --jobs 4 many
          ${self.packages.${system}.btrc-format}/bin/btrc-format check --jobs 4 many
          printf 'int main() {\n\treturn 0;\n}\n' > reference.btrc
          ${self.packages.${system}.btrc-format-shell}/bin/btrc-format write reference.btrc
          test "$(cat reference.btrc)" = 'int main() { return 0; }'
          mkdir -p "$out"
        '';
        # The packaged btrcdoc documents a package it has never seen: it checks a one-module package
        # written here and renders its wiki, with the doctests left to the suites that have a compiler.
        btrcdoc-starts = pkgs.runCommand "btrcdoc-starts-check" { } ''
          mkdir -p probe/Probe
          printf 'manifest-version = 1\n\n[package]\nname = "probe"\nexports = ["Probe"]\n' > probe/Probe/btrc.toml
          printf '//! A probe.\n\n/// The answer.\n///\n/// @returns 42\nint answer() { return 42; }\n' > probe/Probe/Probe.btrc
          ${self.packages.${system}.btrcdoc}/bin/btrcdoc check --no-doctests probe | tee check.txt
          grep -F 'coverage: 1/1 exported symbols documented (100.0%)' check.txt
          ${self.packages.${system}.btrcdoc}/bin/btrcdoc build --out site probe
          grep -F 'The answer.' site/Probe/Probe.html
          mkdir -p "$out"
        '';
        # Tier 2 C11 proof harnesses (errors + UTF-8 runtime proofs and SPSC/MPSC/ConcurrentQueue concurrency proofs).
        proofs-cbmc-c11 = pkgs.runCommand "btrc-proofs-cbmc-c11-check" {
          src = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./src/runtime/core/errors.c
              ./src/runtime/windows-win32/windows_utf.h
              ./tests/proofs/cbmc/errors_proof.c
              ./tests/proofs/cbmc/utf8_harness.c
            ];
          };
          nativeBuildInputs = [ pkgs.stdenv.cc ];
        } ''
          cp -r "$src" source
          chmod -R u+w source
          (
            cd source
            cc -std=c11 -O2 -Wall -Wextra -Wno-unused-function -Werror tests/proofs/cbmc/errors_proof.c -o errors_proof
            ./errors_proof
            cc -std=c11 -O2 -Wall -Wextra -Wno-unused-function -Werror tests/proofs/cbmc/utf8_harness.c -o utf8_harness
            ./utf8_harness
          )
          mkdir -p "$out"
        '';
        proofs-concurrency-c11 = pkgs.runCommand "btrc-proofs-concurrency-c11-check" {
          src = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./tests/proofs/genmc/spsc_proof.c
              ./tests/proofs/genmc/mpsc_proof.c
              ./tests/proofs/genmc/concurrent_queue_proof.c
            ];
          };
          nativeBuildInputs = [ pkgs.stdenv.cc ];
        } ''
          cp -r "$src" source
          chmod -R u+w source
          (
            cd source
            for f in spsc_proof mpsc_proof concurrent_queue_proof; do
              cc -std=c11 -O2 -Wall -Wextra -Werror -pthread "tests/proofs/genmc/$f.c" -o "$f"
              "./$f"
            done
          )
          mkdir -p "$out"
        '';
      } // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
        # lib.vmTest and the testkit package: a machine boots, runs a command,
        # reboots and still has the file it wrote. It boots a VM and needs KVM.
        vm-test = self.lib.vmTest pkgs {
          name = "btrc-vm-test";
          nodes.machine = { };
          scenario = ./tests/native/vm_test/Reboot.btrc;
          settings.marker = "kept-across-the-reboot";
        };
        # The kernel as the host of an emulated USB device; it boots a VM.
        usb-kernel-host = import ./tests/native/usb/usb-kernel-host.nix {
          inherit pkgs;
          btrcpy = self.packages.${system}.btrcpy;
          source = ./tests/native/usb;
        };
        # This machine as a USB device on a loopback controller; it boots VMs.
        usb-gadget-loopback = import ./tests/native/usb/usb-gadget-loopback.nix {
          inherit pkgs;
          btrcpy = self.packages.${system}.btrcpy;
          source = ./tests/native/usb;
        };
        # Filesystems served by a program, used through the kernel; it boots a VM.
        userspace-filesystem = import ./tests/native/userspace/userspace-filesystem.nix {
          inherit pkgs;
          btrcpy = self.packages.${system}.btrcpy;
          source = ./tests/native/userspace;
        };
        # A Bluetooth HID device and its host on emulated controllers; it boots a VM.
        bluetooth-hid-loopback = import ./tests/native/bluetooth/bluetooth-hid-loopback.nix {
          inherit pkgs;
          btrcpy = self.packages.${system}.btrcpy;
          source = ./tests/native/bluetooth;
        };
      });
    };
}

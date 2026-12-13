{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
  outputs = {
    self,
    nixpkgs,
    flake-utils,
    rust-overlay,
  }:
    flake-utils.lib.eachDefaultSystem
    (
      system: let
        overlays = [(import rust-overlay)];
        pkgs = import nixpkgs {
          inherit system overlays;
        };
        rustToolchain = pkgs.pkgsBuildHost.rust-bin.fromRustupToolchainFile ./rust-toolchain.toml;

        # native build inputs
        c-nativeBuildInputs = with pkgs; [
          cmake
        ];
        parser-nativeBuildInputs = [
          pkgs.python314Packages.hatchling
        ];

        # propagated build inputs
        parser-propagatedbuildInputs = with pkgs; [
          python314Packages.lief
        ];

        packages = with pkgs; [
          bat
          alejandra
          mdformat
          python314Packages.mdformat-gfm
          cargo-expand
          llvmPackages_22.clang-tools
          llvmPackages_22.clang
          llvmPackages_22.lldb
          llvmPackages_22.lld
          ninja
          neocmakelsp
          conan
          gh
          typst
          rustToolchain
          rustup
          xxd
          zip
          just
          gersemi
          basedpyright
          ruff
          python314
          python314Packages.pytest
          python314Packages.hypothesis
          python314Packages.twine
          python314Packages.wheel
          python314Packages.pytest-xdist
        ];
      in let
        readPyVersion = file:
          builtins.head (
            builtins.match ".*__version__ = \"([^\"]+)\".*" (builtins.readFile file)
          );
        parserCoreMeta = fromTOML (builtins.readFile ./parser/emtrace-core/pyproject.toml);
        parserMeta = fromTOML (builtins.readFile ./parser/emtrace/pyproject.toml);
        rustMeta = fromTOML (builtins.readFile ./rust/Cargo.toml);
        parserCorePkg = pkgs.python314Packages.buildPythonPackage {
          pname = parserCoreMeta.project.name;
          version = readPyVersion ./parser/emtrace-core/emtrace_core/_version.py;
          src = ./parser/emtrace-core;
          pyproject = true;
          nativeBuildInputs = parser-nativeBuildInputs;
        };
        nixClangToolchain = pkgs.writeText "nix_clang.json" ''
          {
              "version": 8,
              "configurePresets": [
                  {
                      "name": "cc_toolchain",
                      "hidden": true,
                      "cacheVariables": {
                          "CMAKE_C_COMPILER": "${pkgs.llvmPackages_22.clang}/bin/clang",
                          "CMAKE_CXX_COMPILER": "${pkgs.llvmPackages_22.clang}/bin/clang++"
                      }
                  }
              ]
          }
        '';
        nixClangWrapper = pkgs.writeText "nix_clang.cc.json" ''
          {
              "$schema": "https://cmake.org/cmake/help/v3.28/_downloads/3e2d73bff478d88a7de0de736ba5e361/schema.json",
              "version": 8,
              "include": ["common.json", "generated/nix_clang.json"],
              "configurePresets": [
                  {
                      "name": "cc",
                      "hidden": true,
                      "inherits": ["gnu-flags", "cc_toolchain"],
                      "binaryDir": "build/@BUILD_DIR@/nix_clang/''${presetName}",
                      "cacheVariables": {
                          "CMAKE_C_FLAGS": "-fdiagnostics-color=always",
                          "CMAKE_CXX_FLAGS": "-fdiagnostics-color=always"
                      }
                  }
              ]
          }
        '';
        nixGccToolchain = pkgs.writeText "nix_gcc.json" ''
          {
              "version": 8,
              "configurePresets": [
                  {
                      "name": "cc_toolchain",
                      "hidden": true,
                      "cacheVariables": {
                          "CMAKE_C_COMPILER": "${pkgs.stdenv.cc}/bin/gcc",
                          "CMAKE_CXX_COMPILER": "${pkgs.stdenv.cc}/bin/g++"
                      }
                  }
              ]
          }
        '';
        nixGccWrapper = pkgs.writeText "nix_gcc.cc.json" ''
          {
              "$schema": "https://cmake.org/cmake/help/v3.28/_downloads/3e2d73bff478d88a7de0de736ba5e361/schema.json",
              "version": 8,
              "include": ["common.json", "generated/nix_gcc.json"],
              "configurePresets": [
                  {
                      "name": "cc",
                      "hidden": true,
                      "inherits": ["gnu-flags", "cc_toolchain"],
                      "binaryDir": "build/@BUILD_DIR@/nix_gcc/''${presetName}",
                      "cacheVariables": {
                          "CMAKE_C_FLAGS": "-fdiagnostics-color=always",
                          "CMAKE_CXX_FLAGS": "-fdiagnostics-color=always"
                      }
                  }
              ]
          }
        '';
      in
        with pkgs; {
          devShells.default = mkShell {
            nativeBuildInputs =
              parser-nativeBuildInputs
              ++ c-nativeBuildInputs;
            propagatedBuildInputs = parser-propagatedbuildInputs;
            inherit packages;
            shellHook = ''
              repo_root="$PWD"
              if command -v git >/dev/null 2>&1; then
                repo_root="$(git rev-parse --show-toplevel 2>/dev/null || printf '%s' "$PWD")"
              fi
              mkdir -p "$repo_root/.nix-bin" "$repo_root/c/profiles" "$repo_root/c/profiles/generated"
              ln -sf "${llvmPackages_22.clang-unwrapped}/bin/clang" "$repo_root/.nix-bin/clang-unwrapped"
              export PATH="$repo_root/.nix-bin:$PATH"
              install -D -m 644 ${nixClangToolchain} "$repo_root/c/profiles/generated/nix_clang.json"
              install -D -m 644 ${nixGccToolchain} "$repo_root/c/profiles/generated/nix_gcc.json"
              if [ ! -e "$repo_root/c/profiles/nix_clang.cc.json" ]; then
                install -m 644 ${nixClangWrapper} "$repo_root/c/profiles/nix_clang.cc.json"
              fi
              if [ ! -e "$repo_root/c/profiles/nix_gcc.cc.json" ]; then
                install -m 644 ${nixGccWrapper} "$repo_root/c/profiles/nix_gcc.cc.json"
              fi
            '';
          };

          packages.parser-core = parserCorePkg;

          packages.parser = pkgs.python314Packages.buildPythonPackage {
            pname = parserMeta.project.name;
            version = readPyVersion ./parser/emtrace/emtrace/_version.py;
            src = ./parser/emtrace;
            pyproject = true;
            nativeBuildInputs = parser-nativeBuildInputs;
            propagatedBuildInputs = [parserCorePkg] ++ parser-propagatedbuildInputs;
          };

          packages.rust = pkgs.rustPlatform.buildRustPackage {
            pname = rustMeta.package.name;
            version = rustMeta.package.version;
            src = ./rust;
            cargoLock.lockFile = ./rust/Cargo.lock;
          };

          packages.c = nixpkgs.legacyPackages.${system}.stdenv.mkDerivation {
            pname = "emtrace";
            src = ./c;
            version = "0.1.0";
            nativeBuildInputs = c-nativeBuildInputs;
            buildPhase = ''
              cmake --build .
            '';
            installPhase = ''
              cmake --build . --target install
            '';
          };
          packages.default = packages.parser;
        }
    );
}

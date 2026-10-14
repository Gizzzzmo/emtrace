# Agent Guidelines for emtrace

## Build/Test Commands

- **CMake configure**: `just conf <preset>`
- **CMake configure all**: `just conf_all`
- **Switch CMake profile**: `just switch <profile> [<type>]` (lists profiles
  without arguments); also refreshes `c/build/HEAD`, a link (junction on
  Windows) to the build root of the current branch, or commit when HEAD is
  detached
- **CMake build**: `just cb <preset>`
- **Rust build**: `just cargo build`
- **Build all**: `just build_all`
- **CMake run tests**: `just ctest --preset <preset>`
- **Rust run tests**: `just cargo test`
- **End-to-end tests**: `just eetest`
  - select tests for one language implementation: `just eetest -m c`,
    `just eetest -m cpp`, `just eetest -m rust` (or `just eetest -k 'c:'`)
  - the C/C++ build dirs come from the `binaryDir` of the selected profile in
    `c/profiles/cc.json` (pixi, nix, and plain toolchains all work without
    flags); override with `--c-build-dir DIR` (repeatable) or
    `EMTRACE_C_BUILD_DIRS` (path-separated), or `tests/build_dirs.json`. Without
    a usable profile the run fails instead of silently testing nothing
    (`--rust-build-dir` / `EMTRACE_RUST_BUILD_DIRS` for Rust)
- **Python parser unit tests**: `just test_parser` (or `just test_parser_core` /
  `just test_parser_emtrace`)
- **Python parser fuzz tests (long-running)**: `just fuzz`
- **All tests**: `just test`
- **Rust run binary**: `just cargo run --bin <binary>`
- **Lint C/C++ code**: `just tidy`
- **Lint Rust code**: `just clippy`
- **Lint Python code**: `just ruff check`
- **Lint all**: `just lint`
- **Run C Preprocessor**: `just pp <source-file>`
- **Format C/C++ code**: `just clang-format`
- **Format Rust code**: `just cargo fmt`
- **Format Python code**: `just ruff format`
- **Format Nix code**: `just alejandra`
- **Format Markdown code**: `just mdformat`
- **Format all**: `just fmt`

## Code Style Guidelines

### C and C++ Code (c/)

- Follow `c/.clang-format` configuration (100 column limit, 4-space indent,
  pointer alignment left)
- C code should be C99 compliant, except for how the section placement is
  specified
- Use header guards: `#ifndef EMTRACE_EMTRACE_H` format is enforced by
  clang-tidy's llvm-header-guard check
- C file endings: `.c` and `.h`
- C++ file endings : `.cpp` and `.hpp`
- Include `extern "C"` blocks for C++ compatibility in C headers
- Follow `c/.clang-tidy` `readability-identifier-naming` settings for naming
  conventions, although these are relaxed in tests, and examples with their own
  `.clang-tidy`
- Use `static inline` for header-only functions
- private headers of a target are in an `include/` subdirectory of the
  respective source directory
- In C always use typedefs for enums, structs and unions

### CMake code (c/)

- Follow `.gersemirc` configuration for style (100 column limit, 4-space indent)

### Rust Code (rust/)

- Edition 2024, standard Rust formatting conventions
- Use `unsafe` blocks sparingly and document safety
- Module structure: `mod name { }` with pub exports
- Trait implementations for type extensions
- Use const generics for compile-time computations
- Test modules with `#[cfg(test)]` and `#[test]` attributes

### Python code (parser/)

- Split into two packages under `parser/`:
  - `parser/emtrace-core/` (`emtrace-core` / `import emtrace_core`): pure-Python
    core library with zero third-party dependencies and no CLI; operates only on
    `bytes`/`bytearray`/`memoryview`, stream callables, and dicts
  - `parser/emtrace/` (`emtrace` / `import emtrace`): higher-level executable-
    and section-aware library + binary editing (`lief`) + CLI wrapper
- Use type annotations pervasively
- use ruff for formatting

### Build System and Configuration files

- Keep `flake.nix` up-to-date with all necessary packages for development
- Follow `alejandra.toml` for configuration for nix code style (2-space indent)
- Keep `rust/Cargo.toml`, `parser/emtrace-core/pyproject.toml`, and
  `parser/emtrace/pyproject.toml` up-to-date with relevant dependencies

### Documentation

- Follow `.mdformat.toml` for markdown style (100 column limit)
- Keep documentation up-to-date with all changes:
  - Remove documentation that is out-of-date
  - Document all new features

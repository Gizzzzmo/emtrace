#!/usr/bin/env -S just --justfile

ECHO := 'cmake -E echo'
# echo no newline
ECHO_NNL := 'cmake -E echo_append'
CAT := 'cmake -E cat'
CP := 'cmake -E copy'
SWITCH_PROFILE := 'cmake -P c/scripts/switch-profile.cmake'
DEFAULT_PRESET := x'${DEFAULT_PRESET:-dbg}'

GEN_DIR := 'c/profiles/generated'
SAMPLE_PROFILES := if os() == "windows" {"c/profiles/CMakeProfilesSampleWindows.json"} else {"c/profiles/CMakeProfilesSample.json"}
SAMPLE_CC_PROFILE := if os() == "windows" {"c/profiles/cc_windows.json.sample"} else {"c/profiles/cc.json.sample"}

_mkdir := shell("cmake -E make_directory " + GEN_DIR)

_0 := shell(CAT + ' c/profiles/cc.json || ' + CP + ' ' + SAMPLE_CC_PROFILE + ' c/profiles/cc.json')

_1 := shell(CAT + ' c/profiles/CMakeProfiles.json || ' + CP + ' ' + SAMPLE_PROFILES + ' c/profiles/CMakeProfiles.json')

current_preset := shell(CAT + ' ' + GEN_DIR + '/.current_preset || ' + ECHO_NNL + ' ' + DEFAULT_PRESET)
current_build_dir := shell(CAT + ' c/build/.build_dir || ' + ECHO + ' build')

_2 := shell(ECHO_NNL + ' ' + current_preset + ' > ' + GEN_DIR + '/.current_preset')

justfile_dir := if os() == "windows" { shell("cygpath -u '" + justfile_directory() + "'") } else { justfile_directory() }

[no-cd]
emtrace *ARGS:
    python {{justfile_dir}}/parser/emtrace.py {{ARGS}}

gen-header *ARGS:
    python ./c/header-generator/build_macro.py {{ARGS}}

alias genh := gen-header

check-headers:
    mkdir -p c/build
    python ./c/header-generator/build_macro.py ./c/build/comp.h
    python ./c/header-generator/build_macro.py --cpp ./c/build/comp.hpp
    diff ./c/include/c/include/emtrace/emtrace.h ./c/build/comp.h
    diff ./c/include/cxx/include/emtrace/emtrace.hpp ./c/build/comp.hpp

alias checkh := check-headers

hatch_build_core:
    cd parser/emtrace-core && hatchling build

hatch_build_emtrace:
    cd parser/emtrace && hatchling build

hatch_build: hatch_build_core hatch_build_emtrace

twine *ARGS:
    cd parser/emtrace && python -m twine {{ARGS}}

twine_core *ARGS:
    cd parser/emtrace-core && python -m twine {{ARGS}}

alias run := emtrace

alias c := cargo

cargo *ARGS:
    cd rust && cargo {{ARGS}}

ruff *ARGS:
    ruff {{ARGS}}

basedpyright *ARGS:
    basedpyright {{ARGS}}

pytest *ARGS:
    pytest {{ARGS}}

test_parser_core *ARGS:
    cd parser/emtrace-core && pytest {{ARGS}}

test_parser_emtrace *ARGS:
    cd parser/emtrace && pytest {{ARGS}}

test_parser *ARGS: (test_parser_core ARGS) (test_parser_emtrace ARGS)

# Run the parser's property-based fuzz tests with many more examples than in
# the regular test run (Hypothesis profile "fuzz", see parser/emtrace-core/tests/conftest.py).
fuzz *ARGS:
    cd parser/emtrace-core && HYPOTHESIS_PROFILE=fuzz pytest -n auto tests/test_fuzz.py {{ARGS}}
    cd parser/emtrace && HYPOTHESIS_PROFILE=fuzz pytest -n auto tests/test_fuzz_real_sections.py {{ARGS}}

eetest *ARGS: (pytest "-rs" "-n" "auto" ARGS "tests/test_emtrace.py")

test_publish_headers *ARGS: (pytest ARGS "tests/test_publish_headers.py")

test_header_generation *ARGS: (pytest ARGS "tests/test_header_generation.py")

# Build and run the cross-language interop demos (rust/examples/interop_*,
# c/examples/interop_*): the executable owning the entry point always hosts the
# magic - demo 1: Rust executable + C guest library, demo 2: C executable +
# Rust guest staticlib, demo 3: Rust executable + BOTH guest libraries. Each
# demo's decoded trace stream is printed. Needs one prior `just conf` for the C
# build directory.
interop:
    #!/bin/sh
    set -eu
    just cb
    just cargo build --example interop_rust_host
    just cargo build --example interop_rust_guest
    just cargo build --example interop_combined
    just cb
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    echo "== demo 1: Rust executable hosts the magic, C static library is the guest =="
    rust/target/debug/examples/interop_rust_host > "$work/host.bin"
    python3 parser/emtrace.py export rust/target/debug/examples/interop_rust_host --output "$work/host.json" > /dev/null
    python3 parser/emtrace.py run "$work/host.json" --input "file://$work/host.bin"
    echo "== demo 2: C executable hosts the magic, Rust static library is the guest =="
    "{{current_build_dir}}/examples/interop_c_host" > "$work/chost.bin"
    python3 parser/emtrace.py export "{{current_build_dir}}/examples/interop_c_host" --output "$work/chost.json" > /dev/null
    python3 parser/emtrace.py run "$work/chost.json" --input "file://$work/chost.bin"
    echo "== demo 3: one Rust executable hosts the magic for BOTH guest libraries =="
    rust/target/debug/examples/interop_combined > "$work/combined.bin"
    python3 parser/emtrace.py export rust/target/debug/examples/interop_combined --output "$work/combined.json" > /dev/null
    python3 parser/emtrace.py run "$work/combined.json" --input "file://$work/combined.bin"

cmake *ARGS:
    cd c && cmake {{ARGS}}

ctest *ARGS:
    cd c && ctest {{ARGS}}

clang-format *ARGS:
    clang-format $(git ls-files c | grep "\.\(h\|hpp\|c\|cpp\)$") {{ARGS}}

clang-tidy *ARGS:
    cd c && clang-tidy -p build/compile_commands.json $(git ls-files . | grep "\.\(c\|cpp\)$") {{ARGS}}

alias tidy := clang-tidy

cargo-clippy *ARGS: (cargo "clippy" "--" "--remap-path-prefix src/=$(pwd)/src/" ARGS)

alias clippy := cargo-clippy

configure PRESET=current_preset: (cmake "--preset" PRESET)
    @{{ECHO_NNL}} {{PRESET}} > {{GEN_DIR}}/.current_preset
    
alias conf := configure

cbuild PRESET=current_preset: (cmake "--build" "--preset" PRESET)
    @{{ECHO_NNL}} {{PRESET}} > {{GEN_DIR}}/.current_preset

alias cb := cbuild

alejandra *ARGS:
    alejandra $(git ls-files | grep "\\.nix$") {{ARGS}}

mdformat *ARGS:
    mdformat $(git ls-files | grep "\\.md$") {{ARGS}}

gersemi *ARGS:
    gersemi $(git ls-files | grep "\(\\.cmake\|CMakeLists.txt\)$") {{ARGS}}

[no-cd]
preproc FILE:
    clang -std=c23 -E -P -I {{justfile_dir}}/c/test/src/include/ -I {{justfile_dir}}/c/include/c/include {{FILE}} | clang-format | bat --language=c

alias pp := preproc

[parallel]
test: (cargo "test" "--" "--nocapture") (ctest "--preset" "dbg") (ctest "--preset" "rel") (ctest "--preset" "opt-dbg") eetest test_parser test_publish_headers test_header_generation

[parallel]
format: (ruff "format" ".") (cargo "fmt") (clang-format "-i") alejandra mdformat (gersemi "-i")

alias fmt := format

[parallel]
lint: (ruff "check") (basedpyright "--warnings") cargo-clippy (clang-tidy "--use-color") (clang-format "--dry-run" "-Werror") 

[parallel]
conf_all: (configure "dbg") (configure "rel") (configure "opt-dbg")

[parallel]
build_all: (cargo "build" "--release" "--all-targets") (cargo "build" "--all-targets") (cbuild "dbg") (cbuild "rel") (cbuild "opt-dbg") hatch_build

[parallel]
build: (cargo "build" "--all-targets") cbuild

switch PROFILE TYPE='':
    @{{SWITCH_PROFILE}} {{PROFILE}} {{TYPE}} 

list:
    @{{SWITCH_PROFILE}}

# Regenerate the CMake profile fragments written by the pixi activation scripts
# (compiler paths and the `pixi_clang` profile).
init-pixi *ARGS:
    python scripts/pixi_profile.py {{ARGS}}

[windows]
init-msvc:
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/generate-msvc-presets.ps1 \
        -OutputPath c/profiles/generated/msvc_environments.json -Interactive

# Tag and push <TAG_PREFIX><version>, with <version> read from VERSION_FILE
# Details see ./scripts/pre_release.py
release_tag TAG_PREFIX VERSION_FILE MESSAGE *ARGS:
    @python scripts/pre_release.py --version-file {{VERSION_FILE}} \
        --tag-prefix {{TAG_PREFIX}} --message "{{MESSAGE}}" {{ARGS}}

# Publish the Rust crate to crates.io, tagged rust_v<version>
publish_crates: (release_tag "rust_v" "rust/Cargo.toml" "emtrace Rust crate v{version}") (cargo "publish")

# Publish emtrace-core to PyPI, tagged core_v<version>
publish_pypi_core: (release_tag "core_v" "parser/emtrace-core/emtrace_core/_version.py" "emtrace-core v{version}" "--dist-dir" "parser/emtrace-core/dist" "--dist-prefix" "emtrace_core") (twine_core "upload" "dist/*")

# Publish the parser (emtrace) to PyPI, tagged parser_v<version>
publish_pypi: (release_tag "parser_v" "parser/emtrace/emtrace/_version.py" "emtrace parser v{version}" "--dist-dir" "parser/emtrace/dist" "--dist-prefix" "emtrace") (twine "upload" "dist/*")

# Create the GitHub release publishing the C and C++ single-header files for the
# version in c/VERSION (tag: c_v<version>), using the changelog in
# c/build/changelog-v<version>.md.
publish_headers *ARGS: check-headers
    python scripts/publish_headers.py {{ARGS}}

# Render the documentation in docs/ (currently only the trace format spec)
# to html, and pdf
render_docs:
    #!/bin/sh
    set -eu
    version="$(cat docs/VERSION)"
    mkdir -p docs/build
    typst compile --features html --format html \
        --input markdown=trace_format.md \
        --input title="Trace Format" \
        --input version="$version" \
        docs/markdown_template.typ docs/build/trace_format.html
    typst compile --input pdf=1 \
        --input markdown=trace_format.md \
        --input title="Trace Format" \
        --input version="$version" \
        docs/markdown_template.typ docs/build/trace_format.pdf
    cp docs/site/style.css docs/build/style.css
    python docs/site/build.py inject-css docs/build/trace_format.html style.css

alias docs := render_docs

# Publish the documentation in docs/ as a GitHub release (tag docs_v<version>;
# assets trace_format.md and trace_format.pdf) and to the project's GitHub Pages
# site.
publish_docs *ARGS: render_docs
    #!/bin/sh
    set -eu

    mdformat --check docs/*.md

    version="$(python scripts/pre_release.py --version-file docs/VERSION \
        --tag-prefix docs_v --message 'emtrace documentation v{version}')"
    tag="docs_v$version"

    gh release create "$tag" \
        --verify-tag \
        --title "emtrace documentation v$version" \
        --generate-notes \
        docs/trace_format.md \
        docs/build/trace_format.pdf \
        "$@"

    work="$(mktemp -d)"
    site="$work/site"
    trap 'git worktree remove --force "$site" 2>/dev/null || true; rm -rf "$work"' EXIT

    if git show-ref --verify --quiet refs/heads/gh-pages; then
        git worktree add "$site" gh-pages
    elif git ls-remote --exit-code --heads origin gh-pages >/dev/null 2>&1; then
        git worktree add --track -b gh-pages "$site" origin/gh-pages
    else
        git worktree add --orphan -b gh-pages "$site"
    fi

    # newest version, served from /docs/
    mkdir -p "$site/docs/$tag"
    cp docs/build/trace_format.html "$site/docs/index.html"
    cp docs/trace_format.md "$site/docs/trace_format.md"
    cp docs/build/trace_format.pdf "$site/docs/trace_format.pdf"
    cp docs/site/style.css "$site/docs/style.css"
    # immutable archive of this release, served from /docs/<tag>/
    cp docs/build/trace_format.html "$site/docs/$tag/index.html"
    cp docs/trace_format.md "$site/docs/$tag/trace_format.md"
    cp docs/build/trace_format.pdf "$site/docs/$tag/trace_format.pdf"
    cp docs/site/style.css "$site/docs/$tag/style.css"

    cp docs/site/style.css "$site/style.css"
    touch "$site/.nojekyll"
    python docs/site/build.py landing docs/site/index.html "$site" "$site/index.html"

    git -C "$site" add --all
    if git -C "$site" diff --cached --quiet; then
        echo "docs v$version is already deployed" >&2
    else
        git -C "$site" commit -m "docs v$version"
        git -C "$site" push origin gh-pages
    fi
    git worktree remove --force "$site"

    # serve the gh-pages branch at https://<owner>.github.io/<repo>/ (no-op when
    # already enabled)
    repo="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
    gh api "repos/$repo/pages" >/dev/null 2>&1 ||
        gh api --method POST "repos/$repo/pages" \
            -f "source[branch]=gh-pages" -f "source[path]=/"

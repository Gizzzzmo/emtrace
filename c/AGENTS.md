# Emtrace for C / C++

Currently there is only a single implementation in C, that works in C++. I plan
on adding a dedicated C++ implementation later.

The entire implementation consists of a single
[header](./include/c/include/emtrace/emtrace.h), large parts of which (several
recursive `__VAR_ARGS__` macros) are auto-generated using a
[python script](./header-generator/build_macro.py). The non-auto-generated parts
are [here](./header-generator/emtrace_template.h).

Useful commands:

```bash
just genh    # regenerate the header file from the template and macro generator
just checkh  # check that the header file is up to date
```

## C++ implementation

The dedicated C++ header
([emtrace.hpp](./include/cxx/include/emtrace/emtrace.hpp)) is generated from
[emtrace_header.hpp](./header-generator/cxx/emtrace_header.hpp) the same way. It
is only built with `EMTRACE_ENABLE_CXX=ON`. Tests for it come in two kinds:

- Unit tests in [test/cxx](./test/cxx) (the `cxx_tests` target, run by
  `just ctest --preset <preset>`). They check the exact bytes written to a sink,
  so they don't need the parser.
- End-to-end tests in [examples/cpp](./examples/cpp) (`test_*.cpp`), which
  contain their expected output in a `.emt_exp` section, and are run through the
  parser by `just eetest`. Each is built twice, once plain and once as a
  `_cobs_cpp` variant, with the exception of tests that configure their own sink
  (`test_custom_sink`, `test_global_sink*`, `test_section`). New ones have to be
  added to `examples/CMakeLists.txt` and `tests/test_emtrace.py`.

## Windows / MSVC

`just switch msvc cc && just conf dbg` (and the same for `clang`) use the
environment from [MSVCEnvironments.json](./profiles/MSVCEnvironments.json). The
`msvc-flags` preset in [common.json](./profiles/common.json) passes the flags the
headers rely on, which are worth knowing about when a build breaks on MSVC:

- `/Zc:preprocessor`: the traditional preprocessor mis-expands the variadic
  macros (arguments end up inside the `MTRACE` lambda body).
- `/Zc:__cplusplus`: otherwise `__cplusplus` is `199711L` and the header takes
  pre-C++11 paths.
- `CMAKE_C_STANDARD=17`: `_Alignas` (used to place the records in `.emtrace`)
  needs C11 or later.

MSVC specific pitfalls that the headers work around:

- `__declspec(allocate())` requires the section to be declared first
  (`#pragma section`), and only accepts a bare integer literal in
  `__declspec(align())`, so alignment is expressed via `alignas`/`_Alignas`.
- MSVC ignores an alignment specifier on a *later* declaration of
  `g_emt_default_magic`, so the alignment has to be on its first declaration.
- Function-local statics placed in a custom section with
  `__declspec(allocate())` are silently dropped in C++ mode, so the `PHDR` record
  is defined at namespace scope.
- Constant initializing a `std::vector` (debug CRT iterator proxies allocate) is
  impossible with `/Od` and `/MDd`, so the global-sink examples fall back to the
  factory form there.
- Records aligned beyond 4096 bytes need `/ALIGN` (PE images default to 4096);
  `cxx_tests` sets it because one test aligns a record to 8192 bytes.


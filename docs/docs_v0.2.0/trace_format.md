# Trace Format

This document describes the format of the binary data in the `.emtrace` and
`.emtmeta` sections of executables, and the format of the runtime-emitted trace
stream.

## Sections

Trace metadata is split across two sections:

- **`.emtrace`** holds the single `MGIC` record and all `TRCE` records. Every
  `TRCE` record is addressed at runtime by a shifted pointer (absolute or
  `MGIC`-relative), so every record in `.emtrace` is subject to the section's
  `EMT_ALIGNMENT_POWER` alignment and pointer-encoding rules.
- **`.emtmeta`** is an optional section for metadata records that are never
  addressed by runtime pointers — currently `PHDR` (packet header) records, and
  future global metadata such as type aliases. Because records in `.emtmeta` are
  not referenced by runtime pointers, they do not need `2^EMT_ALIGNMENT_POWER`
  alignment, do not push `TRCE` records further from `MGIC`, and can be read
  without scanning all `TRCE` records.

Neither section is read by the program at runtime; in custom (e.g. embedded)
linker scripts both should be placed in non-loadable `(INFO)` / `NOLOAD` regions
with `KEEP(*(.emtrace))` and `KEEP(*(.emtmeta))` so that the linker does not
discard unreferenced metadata under `--gc-sections`.

## Record Framing

The trace format consists of multiple records. Each record starts with the
ascii-encoded string `EMT`, followed by seven single-byte numbers. The first
four of these are offset pointers relative to the start of the record:

- The first byte points to the record type, a four-byte string.
- The second byte points to an `size_t` value indicating the total size of the
  record (starting from `EMT`) in bytes.
- The third byte points to the payload data of the record.
- The fourth byte points to an `size_t` value used to determine the endianness
  of the record (see below).

The remaining three single-byte numbers describe the record itself:

- The byte-width of `size_t` within this record. All `size_t` values belonging
  to this record — including the total size and the endianness probe — are
  stored with this width.
- The major version of the record type's layout.
- The minor version of the record type's layout.

The first fourteen bytes (`EMT`, the seven numbers, and the four-byte type
string) are called the record *framing*. These pointed-to pieces of data *must
not overlap* with either each other, or with the framing.

**Example (where size_t is four-byte little-endian)**

```txt
             byte-width of size_t and version numbers           endianness probe
                                       vv vvvv                     vvvv vvvv
index (hex):  0    2    4    6    8    a    c    e    10   12   14   16   18   1a   1c   1e
record:       454d 540a 0e16 1204 0100 424c 5542 1f00 0000 0001 0203 4d79 5061 796c 6f61 64
as ASCII:     E M  T                   B L  U B                      M y  P a  y l  o a  d
                     ^^ ^^^^ ^^                  ^^^^ ^^^^         
pointers to type, size, payload, and endianness      total size of the record, 0x1f bytes
```

This record has type `BLUB`, and contains the ASCII-encoded payload `MyPayload`.
Note that `BLUB` isn't (currently) a valid record type. The point is that this
outer framing is generic, and can therefore be extended with new record types in
the future.

There may be arbitrary internal padding bytes between pointed-to data *inside* a
record that don't affect the record-type or -payload, and the order in which
record-type, -size, -payload, and the endianness probe may be chosen
arbitrarily.

*Between* two records any bytes may appear, except the `EMT` sequence which
always signifies the beginning of a new record.

## Record Metadata

Every record is fully self-describing: a parser can locate, measure, and decode
any record without consulting any other record. The following metadata is
carried by *every* record in its framing.

### Endianness Probe

Each record contains an endianness probe: a `size_t` value, stored with the
record's `size_t` width, whose bytes are — from least to most significant —
`0x00`, `0x01`, `0x02`, and so on. For example, with a `size_t` width of four
the probe value is `0x03020100`. When stored in little-endian byte order the
probe bytes appear in increasing order (`00 01 02 03`); when stored in
big-endian byte order they appear in decreasing order (`03 02 01 00`). A parser
can therefore determine the endianness of all `size_t` values in a record from
the probe alone.

### Record Type Versions

Every record carries the major and minor version of its record type's layout.
Record types are versioned independently: the `MGIC` record layout has its own
version, the `TRCE` record layout has its own version, and future record types
carry their own versions.

- A change of the major version signals an incompatible change of the record's
  layout. Parsers must not attempt to decode records whose major version they do
  not know.
- A change of the minor version signals a backwards-compatible change, e.g. the
  addition of new values or optional fields. Parsers that encounter a minor
  version higher than the one they know may attempt to decode the record with
  the rules of the known minor version.

The descriptions in this document are for versions 3.0 for `MGIC`, 3.0 for
`TRCE`, and 1.0 for `PHDR`.

## Record Types

Currently there exist three record types, but the uniform `EMT`-prefix scheme
described above allows for future extensions in a way where older parsers can
skip over unknown record types.

### Magic Record `MGIC`

The magic record lives in `.emtrace` and contains the global metadata about the
trace data that cannot be derived from the individual records. In a normal file
format this would be specified to be at the start of the file. But since the
only way to force most compilers to do this is with a custom linker script, this
record may appear *anywhere* in `.emtrace`, but must contain a long (32 byte)
*magic* byte-string that is unlikely to appear anywhere else.

In other words, to parse trace data, first search for these magic bytes, then
parse the record it is contained in, and then use the parsed metadata to parse
the runtime stream.

There must be *exactly one* `MGIC` record in `.emtrace`. Only the final linked
artifact (executable or shared object) contains a `MGIC` record. Intermediate
artifacts — object files and static archives — contain only self-describing
records, so that records from artifacts built with different emtrace versions
can be merged by the linker and still be decoded individually.

In hexadecimal the magic string is:

`d197f522 d9269fd1 ad703392 f659dfd0 fbecbd60 971325e8 9201b25a 385d9ec7`

It must lie at the beginning of the magic record's payload.

The metadata is structured as follows: Immediately after the magic string there
are five more single-byte integers:

- The first describes how many bytes make up an `emt_ptr_t`, does not need to be
  a power of 2. It is ignored by the *MGIC-delta* pointer encoding, which has no
  fixed width.
- The second contains the `EMT_ALIGNMENT_POWER`. All output `emt_ptr_t` will
  need to be multiplied by `2^EMT_ALIGNMENT_POWER` to get the actual pointer
  value.
- The third is a *stream encoding* id, currently one of:
  - `0`: trace stream consists of raw binary data.
  - `1`: trace stream consists of COBS-packets.
  - `2`: trace stream consists of COBS-packets interleaved with raw binary
    *passthrough* data.
- The fourth is a *pointer encoding* id:
  - `1`: *absolute* — each pointer is the runtime address of its `TRCE` record,
    right-shifted by `EMT_ALIGNMENT_POWER`, with no initialization value.
  - `2`: *MGIC-delta* — each pointer is a zigzag LEB128 varint holding the
    difference between the runtime address of its `TRCE` record and the runtime
    address of the `MGIC` record, right-shifted by `EMT_ALIGNMENT_POWER`.
- The fifth is a *flags* bitmask:
  - Bit `0` (`0x01`): *packet header present* — every runtime event starts with
    the packet header arguments described by the `PHDR` record in `.emtmeta`.
  - Bits `1`–`7`: reserved and must be `0`. Parsers must reject `MGIC` records
    with unknown flag bits set.

The pointer encoding value `0` is reserved and invalid. The absolute encoding
cannot recover the ASLR slide from the stream. A parser therefore needs the
runtime address of section offset 0: from the executable's section metadata when
the image is not position-independent, or from an explicit load offset / section
address otherwise.

### Alignment

`EMT_ALIGNMENT_POWER` is a global property of the `.emtrace` section: every
record in `.emtrace` must start at an address that is a multiple of
`2^EMT_ALIGNMENT_POWER` — both relative to the start of the section, and in the
loaded binary's virtual address space. This guarantees that shifting runtime
addresses right by the alignment power, as described below, is lossless. Records
in `.emtmeta` are never addressed by runtime pointers and are not subject to
this alignment requirement.

Since records are self-describing but the alignment power is only declared in
the `MGIC` record, inspection tools verify consistency:

- For a linked binary: the section's alignment (`sh_addralign`) must be at least
  `2^EMT_ALIGNMENT_POWER`, and every record must start at a
  `2^EMT_ALIGNMENT_POWER`-aligned offset within the section.
- For a static archive: the *highest possible alignment power* is the largest
  power of two that every record of the archive is guaranteed to be aligned to
  in any linking. The linker aligns each input section to its own
  `sh_addralign`, while the offsets of records within a member's section are
  fixed, so for each member it is the smaller of the member's section alignment
  (`sh_addralign`) and the common alignment of all record starts within that
  member's section. The overall value is the minimum of this quantity across all
  members that contain an `.emtrace` section. Standard linkers cannot realign
  individual records (records are opaque bytes inside one section), so this
  bound is tight.

If a static archive is built with a different `EMT_ALIGNMENT_POWER` than the
binary it is linked into, the archive's records may not be sufficiently aligned
in the final binary. The inspection tools detect this mismatch.

### Trace Record `TRCE`

Each `TRCE` record lives in `.emtrace` and describes a single trace in the
program. It contains a format string, a formatter id, and a tree-like
description of the types of all values that are later emitted at runtime when
`EMTRACE()` is invoked, thus enabling decoding the runtime stream.

The type information takes the form of a tree because types can be nested. For
example to decode a sequence (`list`-type) of values we also need to know what
the type of the elements *in the sequence* is. This nesting can be arbitrarily
deep, allowing e.g. lists of lists of numbers, or lists of structs.

Each type is thus described by:

- its type identifier, an ASCII-string
- a `size` field together with a *size flag*; what the `size` field holds
  depends on the flag (see below)
- its *padding*: the number of bytes following the value in the runtime stream,
  which are discarded
- a description of all its children, each of which also has a name

Types without children are called *leaves*, types with children *composites*.
Every runtime *element* of a composite is the concatenation of one value per
child, in the order of the children. A composite with a single child is thus a
sequence of values of that child's type (e.g. a list), a composite with several
children and one element is a record of values (e.g. a struct), and a composite
with several children and several elements is a sequence of records.

The size flag determines the interpretation of the `size` field and the shape of
the corresponding runtime data:

- `EMT_FLAG_STATIC`: the runtime stream contains exactly `size` bytes (leaves),
  or exactly `size` elements (composites).
- `EMT_FLAG_NULL_TERMINATED`: the runtime stream consists of the value's content
  followed by a terminator made of the number of consecutive null bytes given by
  `size`. A single null byte (`size = 1`) terminates a string; other values make
  null-delimited terminators possible for non-byte-aligned types (e.g.
  `size = 8` for a sequence of pointers terminated by a null pointer). The
  terminator is only recognized where the next content would start: at the start
  of an element (composites), or at a multiple of `size` bytes after the start
  of the content (leaves).
- `EMT_FLAG_LENGTH_PREFIXED`: the runtime stream begins with a count encoded as
  an unsigned LEB128 varint (the value of `size` is irrelevant here), followed
  by that many bytes (leaves) or elements (composites).

How a value is split up in the runtime stream is thus fully determined by the
type tree: sizes, size flags, padding, and children. The type identifiers carry
no meaning for this, and this specification doesn't prescribe any; they are
labels that a parser uses to decide how to *interpret* the bytes of a value,
once the runtime stream has been split up into the values of the type tree.

Padding follows a value's content (and its terminator, if any). Emitters that
output the memory of a struct as-is describe it as a composite with one element
whose children are the struct's members, where every member's padding is the gap
between its end and the start of the next member, or the end of the struct for
the last member. The content of a value therefore spans exactly the bytes of its
in-memory representation (`sizeof` of its type), and its padding is the gap
after it within its parent. Since C and C++ don't allow padding before the first
member of a struct, there is no need for padding before a value; should a format
ever require it, it can be expressed with a zero-size child that only has
padding.

The `TRCE` record's payload serializes all this information as follows (all
"pointers" are really offsets relative to the start of the record, *not the
start of the payload*!!):

- it begins with four `size_t` values:
  - the least significant byte of the first describes the major version of the
    format of the data emitted at runtime for this trace
  - the least significant byte of the second describes the minor version of the
    format of the data emitted at runtime for this trace
  - the third describes the number of types (without their children) whose type
    description follows
  - the fourth is a pointer to the format string
- more `size_t` values follow that describe all types and their children; any
  single type consists of five or six `size_t` values:
  - *only for types that have a parent*: a pointer to the name of the child
  - a pointer to its type id
  - its size
  - its size flag (determines how size to interpret runtime-sizes)
  - its padding
  - the number of child-types
  - the full type-information is serialized, by walking the trees of top-level
    types in pre-order, one after the other
- three more `size_t` values:
  - the formatter identifier
  - a pointer to a source-location string (usually a file path)
  - a source-location line number
- finally all the pointed-to data (format string, type-ids, child-names, source
  locations) follows

All `size_t` values in a `TRCE` record are stored with the record's `size_t`
width and endianness, as described above.

### Packet Header Record `PHDR`

The optional `PHDR` record lives in `.emtmeta` (never in `.emtrace`) and
describes a per-packet header emitted at the beginning of every runtime trace
event — for example a monotonic sequence counter or a timestamp — together with
the format string and formatter used to format it.

The `PHDR` record's payload has the exact same layout as a `TRCE` version 3.0
record: runtime data major and minor version, top-level argument count, format
string pointer, pre-order type trees (with padding), formatter id, source file
pointer, source line, and the pointed-to strings. All `size_t` values in a
`PHDR` record use the `size_t` width and endianness declared by its own framing.

In a linked binary, the presence of `PHDR` records must match bit `0` of the
`MGIC` record's `flags` byte:

- When the packet-header flag is set, `.emtmeta` must exist and contain *exactly
  one* `PHDR` record.
- When the packet-header flag is clear (or for `MGIC` versions prior to 3.0),
  `.emtmeta` (if present) must contain *no* `PHDR` records.

## Runtime Stream Format

At runtime, each trace event writes:

1. **Packet header arguments** *(only when bit `0` of `MGIC` `flags` is set)*:
   the runtime bytes of every top-level argument in the `PHDR` record, encoded
   using the `PHDR` record's runtime data version and endianness.
2. **Record pointer**: identifies the `TRCE` record for this event. Its
   representation depends on the `MGIC` record's pointer encoding:
   - *Absolute*: the `TRCE` record's runtime address, right-shifted by
     `EMT_ALIGNMENT_POWER` and stored in a little-endian `emt_ptr_t`.
   - *MGIC-delta*: an unsigned LEB128 varint containing the zigzag-encoded value
     `(runtime_address(event_record) - runtime_address(MGIC)) / 2^EMT_ALIGNMENT_POWER`.
     The difference is exact because all records in `.emtrace` are aligned. The
     parser recovers the section offset by adding
     `delta × 2^EMT_ALIGNMENT_POWER` to the section offset of the `MGIC` record.
     There is no fixed pointer width and no address bound.
3. **Trace arguments**: the runtime bytes of every top-level argument in the
   referenced `TRCE` record, encoded using that `TRCE` record's runtime data
   version and endianness.

Zigzag encoding maps a signed integer `n` to `(n << 1)` for `n >= 0`, and to
`(-n << 1) - 1` for `n < 0`. The result is then written as an unsigned LEB128
varint (seven bits per byte, least-significant group first, high bit set when
another byte follows).

Each argument (both in the packet header and in the trace body) is serialized
according to its type tree as follows:

- For `EMT_FLAG_STATIC` leaves: exactly `size` bytes.
- For `EMT_FLAG_STATIC` composites: the concatenation of `size` elements, where
  each element is the concatenation of the values of all children (i.e. `size`
  is an element count, not a byte count).
- For `EMT_FLAG_NULL_TERMINATED` values: the content (bytes, or elements),
  followed by the terminator, which is the number of consecutive null bytes
  given by the type's `size` field.
- For `EMT_FLAG_LENGTH_PREFIXED` values: a count, serialized as an LEB128
  varint, followed by that many bytes (leaves), or the concatenation of that
  many elements (composites).
- followed by exactly `padding` bytes, which are discarded for decoding
  purposes.

Argument values in the stream are stored with the endianness of the record
(`PHDR` or `TRCE`) they belong to.

When a packet header is present, its arguments are formatted independently using
the `PHDR` record's format string and formatter, and prepended to the formatted
output of the `TRCE` record. By default, parsers prepend the formatted header
only when starting on a fresh output line (with options to always prepend it or
omit it).

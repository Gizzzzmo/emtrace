// Renders a CommonMark Markdown file through the cmarker package, so that a
// single Markdown source can be compiled both to PDF and to HTML (typst's
// experimental HTML export). Reusable: the Markdown source, document title and
// version are passed as `--input`s.
//
//   typst compile --input markdown=trace_format.md --input title="Trace Format" \
//       --input version=0.1.0 markdown_template.typ out.pdf
//   typst compile --features html --format html --input markdown=trace_format.md \
//       --input title="Trace Format" --input version=0.1.0 \
//       markdown_template.typ out.html
//
// Inputs:
//   markdown (required)  path to the Markdown file, relative to this template
//   title    (optional)  document title
//   version  (optional)  appended to the document title
//   pdf      (optional)  "1" to apply paged-only typography (smaller block code)
#import "@preview/cmarker:0.1.10": render

#let is-pdf = sys.inputs.at("pdf", default: "0") == "1"
#let markdown = sys.inputs.at("markdown")
#let title = sys.inputs.at("title", default: "")
#let version = sys.inputs.at("version", default: "")

#let document-title = if title == "" or version == "" {
  title + version
} else {
  title + " " + version
}

#set document(title: document-title)

#[
  // Typst's layout rules are ignored by the HTML export, so they are only
  // applied when compiling to PDF. The block-code shrink keeps the ASCII art
  // and hex dumps in the trace format spec from overflowing the page.
  #if is-pdf {
    set text(size: 9pt)
    show raw.where(block: true): set text(size: 7pt)
  }

  // `h1-level: 0` keeps the Markdown's headings at Levels 1-6 in the output
  // (cmarker otherwise demotes them below a title it generates itself).
  #outline(title: "Contents", depth: 3)
  #render(read(markdown), h1-level: 0, set-document-title: false)
]

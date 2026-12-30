// Weekly Digest  |  academic-v1. A4 and the two 38 pt margins match chart_style.py.
#let paper = "a4"
#let margins = (left: 38pt, right: 38pt, top: 51pt, bottom: 49pt)
#let d = json("weekly_data.json")
#let en = d.at("language", default: "Mandarin") == "English"
#let synthetic = d.at("synthetic", default: false)
#let fonts = if synthetic and not en {
  ("DejaVu Sans", "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans CJK JP")
} else if en { ("DejaVu Sans",) } else { ("Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", "Noto Sans SC", "DejaVu Sans") }
#let digits = if synthetic { ("DejaVu Sans",) + fonts } else if en { fonts } else { ("Arial", "Liberation Sans", "DejaVu Sans") + fonts }
#let symbols = ("DejaVu Sans", "Noto Sans Symbols 2", "Segoe UI Symbol") + fonts
#let ink = rgb("#152D43")
#let navy = rgb("#1B365D")
#let sea = rgb("#2A6F68")
#let brick = rgb("#A63A50")
#let muted = rgb("#536A7B")
#let rule = rgb("#C9D4DC")
#let wash = rgb("#F1F5F7")
#let blue = rgb("#1B4F72")
#let underline-color = rgb("#8FAFC5")
#let heavy = 1.2pt + ink
#let mid = .7pt + navy
#let hair = .35pt + rule
#let palette = (
  blue: (rgb("#E8EFF6"), navy), red: (rgb("#F7E8EB"), brick),
  green: (rgb("#E4F1EE"), sea), amber: (rgb("#F8EFD8"), rgb("#83581D")),
  gray: (rgb("#EEF1F3"), muted),
)
#let aliases = (TreasuryDirect: "美财政部", "美国财政部": "美财政部", "国家统计局": "统计局")
#let e = json("weekly_editorial.json")
#let coverage = json("coverage.json")
#let news = e.news.map(x => (x.id, x)).to-dict()
#let depth = e.depth.map(x => (x.id, x)).to-dict()
#let pipes = d.pipes.map(x => (x.key, x)).to-dict()
#let issue = d.edition.replace("-", ".")
#let masthead = if synthetic [
  #text(10pt, fill: navy, weight: "bold")[FirstTape] #h(4pt)
  #box(fill: brick, radius: 2pt, inset: (x: 6pt, y: 3pt),
       text(8pt, fill: white, weight: "bold", tracking: .5pt)[SYNTHETIC DEMO])
] else [#text(9pt, weight: "bold", fill: navy)[Weekly Digest]]
#let small(body) = text(8pt, fill: muted, body)
#let accent(body) = text(weight: "bold", fill: sea, body)
#let bar() = line(length: 100%, stroke: .55pt + rule)
#let section(title) = block(above: 12pt, below: 9pt, sticky: true, width: 100%)[
  #set block(spacing: 0pt)
  #text(14.5pt, weight: "bold", title)
  #v(9pt)
  #line(length: 100%, stroke: mid)
]
#let caption(n, name, extra) = block(width: 100%, sticky: true, above: 10pt, below: 5pt)[
  #text(10.5pt, weight: "bold")[#accent(n) #h(5pt)#name] #h(1fr) #small(extra)
]
// Source text has already been normalized in Python. Never parse it as Typst markup.
#let arrow = text(font: symbols, size: .9em, weight: "regular", fill: blue)[↗]
#let original(url, title, latin: false) = {
  let label = text(fill: blue, weight: "bold")[
    #underline(stroke: .45pt + underline-color, offset: 2pt, evade: false,
      text(font: if latin {("DejaVu Sans",) + fonts} else {fonts},
           size: if latin {9.4pt} else {1em}, title))#sym.space.nobreak#arrow
  ]
  link(if synthetic { <provenance> } else { url }, if en { label } else { box(label) })
}
#let badge(row) = {
  let colors = palette.at(row.tone)
  box(fill: colors.at(0), radius: 1.5pt, inset: (x: 2.6pt, y: 1.7pt),
      text(size: if en { 6.8pt } else { 7.2pt }, weight: "bold", fill: colors.at(1))[
        #if row.tone == "gray" [#box(circle(radius: 2pt, fill: white, stroke: .5pt + muted))#h(1.6pt)]#row.tag
      ])
}
#let number(value, delta) = {
  let color = if value == "N/A" {muted}
    else if delta and value.starts-with("+") and value.find(regex("[1-9]")) != none {sea}
    else if delta and value.starts-with("-") and value.find(regex("[1-9]")) != none {brick}
    else {ink}
  text(font: digits, number-width: "tabular", fill: color, value)
}
// Native PDF vectors. One point of headroom above and below an 8 pt value range.
#let spark(row) = {
  let values = row.at("trend", default: ())
  if values.len() < 2 { return small[N/A] }
  let change = row.changes.first()
  let color = if change > 0 { sea } else if change < 0 { brick } else { muted }
  let lo = calc.min(..values)
  let hi = calc.max(..values)
  let points = values.enumerate().map(((i, v)) => (
    1pt + 50pt * i / (values.len() - 1),
    if hi == lo { 5pt } else { 9pt - 8pt * ((v - lo) / (hi - lo)) },
  ))
  box(width: 52pt, height: 10pt, {
    place(top + left, polygon(..points, (51pt, 10pt), (1pt, 10pt),
      stroke: none, fill: color.transparentize(80%)))
    place(top + left, curve(curve.move(points.first()), ..points.slice(1).map(p => curve.line(p)),
      stroke: (paint: color, thickness: 1.05pt, join: "round", cap: "round")))
  })
}
#let board(rows, headers, widths, pad, groups: (), market: false) = {
  set text(size: if en { 7.65pt } else { 8.3pt })
  set par(leading: 2pt)
  let signal = headers.len() - 2
  table(
    columns: widths,
    stroke: none,
    align: (x, y) => (if x == 0 or x > signal {left}
      else if x == signal or (market and x == 3) {center} else {right}) + horizon,
    inset: (x: 3pt, y: pad),
    table.hline(stroke: heavy),
    table.header(..headers.map(h => text(if en { 7.3pt } else { 7.9pt }, fill: ink, weight: "bold", h))),
    table.hline(stroke: mid),
    ..rows.map(r => (
      ..(if r.key in groups { (table.hline(stroke: hair),) } else { () }),
      text(weight: "bold", r.name),
      number(r.display.first(), false), number(r.display.at(1), true),
      ..(if market { (spark(r),) } else { () }),
      ..r.display.slice(2).map(x => number(x, true)),
      ..(if market { () } else { (text(font: digits, size: 7.7pt, fill: muted, r.as_of),) }),
      badge(r), text(if en { 7.3pt } else { 7.8pt }, r.note),
    )).flatten(),
    table.hline(stroke: heavy),
  )
}

// Captions and provenance stay searchable. Both SVGs are exactly as wide as the text block.
#let plate(num, title, sub, file, source, tag, comment) = block(breakable: false, width: 100%)[
  #set block(spacing: 0pt)
  #figure(
    kind: image, numbering: none, supplement: none, gap: 6pt,
    caption: figure.caption(position: top, grid(columns: (1fr,), align: left, row-gutter: 5pt,
      text(11pt, weight: "bold")[#accent(num) #h(5pt)#title], small(sub))),
    grid(columns: (1fr,), align: left, row-gutter: 3pt,
      image(file, width: 100%), text(7.6pt, fill: muted, source)),
  )
  #v(7pt)
  #grid(columns: (if en { 71pt } else { 49pt }, 1fr), accent(tag), text(if en {8.7pt} else {1em}, comment))
]

// English print edition. Both languages share the print grid, vector charts and table primitives.
#import "weekly_common.typ": *
#let title = "Capital Markets & USD Liquidity Weekly"
#set document(title: (if synthetic {"FirstTape · SYNTHETIC DEMO · "} else {""}) + title + " · " + d.edition, author: "FirstTape", date: if synthetic { none } else { auto })
#set text(font: fonts, lang: "en", size: 9.2pt, fill: ink, number-width: "tabular", hyphenate: false)
#set par(leading: .5em, justify: false)
#set page(paper: paper, margin: margins, header: [
  #masthead
  #h(1fr) #small[#if synthetic [#if en [FICTIONAL SCENARIO] else [虚构情景]] else [#d.at("report_location", default: "Global")] #h(5pt) · #h(5pt) #issue]
  #v(4pt)
  #bar()
], footer: context [
  #bar()
  #v(3pt)
  #small(title)
  #h(1fr) #small[#counter(page).display() / #counter(page).final().first()]
])

#let opening(pad) = block(width: 100%, spacing: 0pt)[
  #text(18pt, weight: "bold", title)
  #h(1fr)#if d.preview and not synthetic [#text(7.7pt, fill: sea, weight: "bold")[PREVIEW]]
  #v(7pt)
  #small[Reporting window #h(4pt) #d.start to #d.cutoff]
  #v(12pt)
  #text(11pt, weight: "bold")[Executive Highlights]
  #v(5pt)
  #grid(columns: (12pt, 1fr), row-gutter: 7pt,
        ..e.themes.map(theme => (box(baseline: 1.5pt, circle(radius: 1.4pt, fill: navy)),
                                text(9pt, theme))).flatten())
  #v(6pt)
  #caption("Table 1", "Cross-asset performance", "Yield and spread changes in bp, VIX in points")
  #board(d.markets, ("Asset / indicator", "Latest", "1W", "1W trend", "1M", "YTD", "Signal", "Assessment"),
    (103pt, 52pt, 44pt, 58pt, 44pt, 44pt, 51pt, 1fr), pad, market: true, groups: ("csi300", "y2", "dxy", "gold"))
  #text(7.45pt, fill: muted)[#d.market_caption #if synthetic [Gold in USD/oz. Oil in USD/bbl.] else [DXY uses the ICE index. Gold and WTI use continuous futures (USD/oz and USD/bbl).]]
  #caption("Table 2", "USD liquidity and reserves", "Balances in USD bn, pp in percentage points")
  #board(d.pipes, ("Indicator", "Latest", "1W change", "4W change", "As of", "Signal", "Assessment"),
    (123pt, 51pt, 57pt, 57pt, 63pt, 61pt, 1fr), pad)
  #text(7.45pt, fill: muted)[#if synthetic [Reserves and assets share a Wednesday observation (#pipes.ratio.as_of). All balances and rates are simulated.] else [The reserve ratio uses the latest common Wednesday for H.4.1 and H.8 (#pipes.ratio.as_of). Overnight volumes use New York Fed totals across collateral types where available.]]
]
#layout(size => {
  let initial = 7.3pt
  let regular = opening(initial)
  let excess = measure(regular, width: size.width).height - size.height
  if excess <= 0pt { regular } else {
    let sides = 2 * (d.markets.len() + d.pipes.len() + 2)
    opening(calc.max(2.5pt, initial - (excess + 4pt) / sides))
  }
})

#pagebreak()
#section("Funding conditions and cross-asset pricing")
#plate("Figure 1", "USD liquidity and overnight funding pressure",
  [26 weeks of daily repo activity and weekly balances #h(1fr) #pipes.rrp.name #pipes.rrp.display.first() USD bn  ·  Reserve ratio #pipes.ratio.display.first()],
  "liquidity.svg", [#if synthetic [FirstTape scenario. Daily spreads and facility use, with weekly Wednesday cash and reserve balances.] else [Sources: #coverage.liquidity. Reserves and the Treasury account use H.4.1. Bank assets use H.8.]], "Liquidity", e.liquidity)
#v(9pt)
#plate("Figure 2", "Weekly returns and shifts in the US Treasury curve",
  [Ranked by weekly return #h(1fr) Last common observations on or before each Friday],
  "markets.svg", [#if synthetic [FirstTape scenario. Each line connects five synthetic yields for a single date.] else [Sources: #coverage.markets. Closed markets use the last available close.]], "Cross-asset", e.cross)
#v(8pt)
#block(width: 100%, fill: wash, inset: 8pt, breakable: false)[
  #grid(columns: (64pt, 1fr), accent[Next week], text(8.6pt, e.next))
]

// Adapt leading and gutters to the number and measured length of the selected articles.
// If even the compact setting cannot fit, let whole stories flow rather than clipping them.
#let fit-page(content, width, height) = {
  for density in (1, .86, .72, .58, .44, .30, .16, 0) {
    let body = content(density)
    if density == 0 or measure(body, width: width).height <= height - 2pt { return body }
  }
}
#let stamp(item) = item.date.slice(-5)
#let stories(density) = {
  let pt = 7.15pt + density * 1.55pt
  let gap = .9pt + density * 4.5pt
  for group in d.news {
    let n = group.items.len()
    block(width: 100%, sticky: true, above: gap + 2pt, below: gap, fill: wash, inset: (x: 5pt, y: gap))[
      #text(size: pt + .5pt, accent(group.name)) #h(1fr) #small[#n #if n == 1 [story] else [stories]]
    ]
    for item in group.items {
      let x = news.at(item.id)
      block(width: 100%, above: gap, below: gap, inset: (y: density * 1.65pt), breakable: false)[
        #set text(pt)
        #set par(leading: .75pt + 2.1pt * density)
        #grid(columns: (31pt, 68pt, 1fr), align: left + top,
          text(7.25pt, fill: muted, stamp(item)), text(7.25pt, fill: muted, item.source),
          grid(columns: (1fr,), row-gutter: gap + .7pt,
            original(item.url, x.title), text(pt - .2pt, x.fact)))
      ]
    }
  }
}
// Measure the entire page. A layout region reports its full height even after the heading.
#let news-page(density) = [
  #section("Capital markets news")
  #text(8.5pt, fill: blue)[#if synthetic [Headlines #arrow link to the scenario notes on page four.] else [Select a blue headline with #arrow to open the source.]]
  #h(1fr)#small[#e.news.len() stories · Publication date and source at left]
  #v(5pt)
  #stories(density)
]
#pagebreak()
#layout(size => fit-page(news-page, size.width, size.height))

#let active = d.depth.filter(g => g.items.len() > 0)
#let columns(density) = {
  let gap = 2pt + density * (if synthetic { 10pt } else { 8pt })
  for group in active {
    block(width: 100%, sticky: true, above: gap, below: gap)[
      #set block(spacing: 0pt)
      #text(10.5pt, weight: "bold", group.name)
      #v(gap * .7)
      #bar()
    ]
    for item in group.items {
      let x = depth.at(item.id)
      block(width: 100%, inset: (y: gap * .3), above: gap, below: gap, breakable: false)[
        #set text(8pt + density * 1.4pt)
        #set par(leading: 1.8pt + density * 3pt)
        #grid(columns: (38pt, 1fr), align: left + top,
          small(stamp(item)),
          grid(columns: (1fr,), row-gutter: gap * .65, original(item.url, x.title), text(x.note)))
      ]
    }
  }
}
#let disclosure() = block(breakable: false, width: 100%)[
  #set text(size: 7.95pt, fill: muted)
  #set par(leading: 3.1pt)
  #let label(t) = text(weight: "bold", fill: ink, t)
  #for (key, status) in (("ok", "No new posts this week"), ("seen", "Published"),
                         ("failed", "Source unavailable"), ("filtered", "No selections this week")) {
    let names = d.depth.filter(g => g.items.len() == 0 and g.status == key).map(g => g.name)
    if names.len() > 0 {
      block(below: 4pt)[#label(status): #names.join(" · ")]
    }
  }
  #v(5pt)
  #if synthetic [
    #block(width: 100%)[#label[Scenario notes] #h(5pt) All prices, institutions in the stories and events are fictional. Index names identify simulated series. This edition has no external source links.] <provenance>
  ] else [
  #grid(columns: (78pt, 1fr), row-gutter: 5pt,
    label[Public sources], text((coverage.quotes, coverage.feeds).filter(s => s != "").join(". ") + "."),
    ..(if coverage.gaps != "" { (label[Coverage notes], text(coverage.gaps)) } else { () }),
  )
  ]
  #v(9pt)
  #line(length: 100%, stroke: .5pt + muted)
  #v(8pt)
  #text(9pt, weight: "bold", fill: ink)[AI disclosure and investment disclaimer]
  #v(5pt)
  #if synthetic [
    FirstTape calculated the indicators and charts from a fixed seed and simulated closing prices.
    This text is a bilingual writing sample. The generator makes no network or model calls.
  ] else [
  Software calculates indicators and signals from public data using fixed rules.
  #if d.at("editor_model", default: none) != none [
    The AI model #text(d.editor_model) assisted with summaries and analysis.
  ] else [
    #if d.mode == "Offline replay" [
      Offline replay. This copy uses a saved editorial draft. No new AI model call was made.
    ] else [
      Offline preview. This edition uses source excerpts and rule-based notes. No AI model was called.
    ]
  ]
  ]
  #v(5pt)
  #label[Issue date] #d.edition #h(6pt) · #h(6pt) #if synthetic [Scenario clock] else [Generated] #d.generated (New York time)
  #v(5pt)
  This report is for information and research only. It does not constitute investment advice, an offer,
  or a basis for trading securities or derivatives or making asset allocation decisions.
]
#pagebreak()
#section("Research and commentary")
#layout(size => fit-page(columns, size.width, size.height - measure(disclosure(), width: size.width).height - 14pt))
#v(1fr)
#disclosure()

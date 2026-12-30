#import "weekly_common.typ": *
#set document(title: (if synthetic {"FirstTape · SYNTHETIC DEMO · "} else {""}) + "资本市场与美元流动性周报 · " + d.edition, author: "FirstTape", date: if synthetic { none } else { auto })
#set text(font: fonts, lang: "zh", size: 9.4pt, fill: ink, number-width: "tabular")
#set par(leading: .56em, justify: false)
#set page(paper: paper, margin: margins, header: [
  #masthead
  #h(1fr) #small[#if synthetic [#if en [FICTIONAL SCENARIO] else [虚构情景]] else [#d.at("report_location", default: "Global")] #h(5pt) · #h(5pt) #issue]
  #v(4pt)
  #bar()
], footer: context [
  #bar()
  #v(3pt)
  #small[资本市场与美元流动性周报]
  #h(1fr) #small[#counter(page).display() / #counter(page).final().first()]
])
#let disclosure() = block(width: 100%, breakable: false)[
  #set text(size: 8pt, fill: muted)
  #set par(leading: 3.7pt)
  #let label(t) = text(weight: "bold", fill: ink, t)
  #let model = d.at("editor_model", default: none)
  #if synthetic [
    #block(width: 100%)[#label[情景说明] #h(5pt) 行情、事件与报道中的机构均为虚构。指数名称仅用于标识模拟序列，所列消息均无外部新闻来源。] <provenance>
  ] else [
  #grid(columns: (52pt, 1fr), row-gutter: 5pt,
    label[公开来源], text((if coverage.quotes == "" {""} else {coverage.quotes + "。"}) +
      (if coverage.feeds == "" {""} else {"资讯与专栏取自 " + coverage.feeds + "。"})),
    ..(if coverage.gaps != "" { (label[降级说明], text(coverage.gaps)) } else { () }),
  )
  ]
  #v(9pt)
  #line(length: 100%, stroke: .5pt + muted)
  #v(8pt)
  #text(9pt, weight: "bold", fill: ink)[人工智能生成声明与免责]
  #v(5pt)
  #if synthetic [
    本期使用固定随机种子与虚构收盘价，按正式版规则计算指标和绘制图表。文字为双语排版样稿，生成过程不访问外网，也不调用模型。
  ] else [
  本刊数据指标与状态信号由程序依据公开数据和固定规则计算。#if model != none [
    文字摘要与分析点评由人工智能模型 #text(model) 辅助生成。
  ] else if d.mode.contains("模拟") [
    本期为模拟中文预览，文字为排版样稿，未调用模型 API。
  ] else [
    本期为无密钥预览，仅使用程序短评与原文摘录，未调用模型 API。
  ]
  ]
  #v(5pt)
  #label[产出日期：]#(d.edition)（#if synthetic [模拟时点] else [生成于] #d.generated）#h(5pt)美东时间
  #v(5pt)
  #label[投资免责声明：]本报告仅供信息整理与研究参考，不构成任何证券、衍生品或资产配置的投资建议、要约或买卖依据。
]
#let opening(pad) = block(width: 100%, spacing: 0pt)[
  #text(21pt, weight: "bold")[资本市场与美元流动性周报]
  #h(1fr)#if d.preview and not synthetic [#small[预览本]]
  #v(7pt)
  #small[资讯窗口　#d.start 至 #d.cutoff]
  #v(12pt)
  #text(11.5pt, weight: "bold")[本周要点]
  #v(4pt)
  #grid(columns: (13pt, 1fr), row-gutter: 8.5pt,
        ..e.themes.map(theme => (box(baseline: 1.6pt, circle(radius: 1.45pt, fill: navy)),
                                text(9.7pt, theme))).flatten())
  #v(7pt)
  #caption("表 1", "跨资产周度表现", "收益率和期限利差变动以 bp 计，VIX 变动以点数计")
  #board(d.markets, ("资产 / 指标", "最新值", "1W", "1W 走势", "1M", "YTD", "信号", "评价"),
    (70pt, 59pt, 51pt, 58pt, 51pt, 51pt, 49pt, 1fr), pad, market: true, groups: ("csi300", "y2", "dxy", "gold"))
  #text(7.25pt, fill: muted)[#d.at("market_caption", default: "")#if synthetic [价格均为模拟值，黄金以美元 / 金衡盎司计，原油以美元 / 桶计。] else [美元指数采用 ICE DXY。黄金和 WTI 为连续期货，分别以美元 / 金衡盎司、美元 / 桶计。]]
  #caption("表 2", "美元流动性与准备金管道", "余额与操作量以十亿美元计，pp 表示百分点")
  #board(d.pipes, ("流动性指标", "最新读数", "周变动", "4 周变动", "数据日期", "信号", "评价"),
    (89pt, 67pt, 63pt, 63pt, 58pt, 49pt, 1fr), pad)
  #small[#if synthetic [准备金和银行资产按同一周三对齐（#pipes.ratio.as_of）。本表利率和余额均为模拟值。] else [准备金占比按 H.4.1 和 H.8 共同周三对齐（#pipes.ratio.as_of）。隔夜操作优先取纽约联储全抵押品成交量。]]
]
// Preserve the first spread even when the lead is unusually long.
#layout(size => {
  let regular = opening(6.6pt)
  let excess = measure(regular, width: size.width).height - size.height
  if excess <= 0pt { regular } else {
    let sides = 2 * (d.markets.len() + d.pipes.len() + 2)
    opening(calc.max(3pt, 6.5pt - excess / sides))
  }
})

#section("流动性传导与跨资产定价")
#plate("图 1", "美元流动性与短端资金面压力",
  [过去 26 周的日度利差、隔夜操作与周度余额 #h(1fr) #pipes.rrp.name  #pipes.rrp.display.first() 十亿美元  ·  准备金占比 #pipes.ratio.display.first()],
  "liquidity.svg", [#if synthetic [模拟情景　利差与回购为日度序列，财政账户与准备金余额按周三观测。] else [来源　#coverage.liquidity。准备金与财政账户取自 H.4.1，银行总资产取自 H.8。]], "资金面", e.liquidity)
#v(10pt)
#plate("图 2", "跨资产周度表现与美债收益率曲线位移",
  [周度涨跌幅按表现排序  #h(1fr)  曲线取本周五、上周五及四周前的共同观测值],
  "markets.svg", [#if synthetic [模拟情景　收益率曲线连接同一日的五个模拟期限读数。] else [来源　#coverage.markets。遇休市回溯至有效观测。]], "跨资产", e.cross)
#v(9pt)
#block(width: 100%, fill: wash, inset: 9pt, breakable: false)[
  #grid(columns: (52pt, 1fr), accent[下周观察], text(e.next))
]

#pagebreak()
#section("本周资本市场新闻全览")
#text(8.5pt, fill: blue)[#if synthetic [点击蓝色标题 #arrow 可查看末页情景说明。] else [蓝色带 #arrow 的标题均可点击直达原文。]]
#h(1fr)#small[本期共 #e.news.len() 条  /  日期与来源见左栏]
#for group in d.news {
  let n = group.items.len()
  block(width: 100%, sticky: true, above: 7pt, below: 4pt, fill: wash, inset: (x: 5pt, y: 4pt))[
    #accent(group.name) #h(1fr) #small[#n 条#if n < 4 [，本周入选不足四条]]
  ]
  for item in group.items {
    let x = news.at(item.id)
    block(width: 100%, inset: (y: if synthetic { 3.1pt } else { 1.6pt }), above: 3pt, below: 3pt, breakable: false)[
      #set text(9pt)
      #set par(leading: 3.2pt)
      #grid(columns: (32pt, 54pt, 1fr), align: left + top,
        small(item.date.slice(5)), small(aliases.at(item.source, default: item.source)),
        grid(columns: (1fr,), row-gutter: 5.3pt,
          original(item.url, x.title), text(8.6pt, x.fact)))
    ]
  }
}

#pagebreak()
#section("深度与专栏精选")
#let active = d.depth.filter(g => g.items.len() > 0)
#for group in active {
  block(width: 100%, sticky: true, above: 17pt, below: 7pt)[
    #set block(spacing: 0pt)
    #text(11pt, weight: "bold")[#group.name]
    #v(8pt)
    #bar()
  ]
  for item in group.items {
    let x = depth.at(item.id)
    // A closing disclosure should never take up a new page on its own.
    block(width: 100%, inset: (y: 4pt), above: 12pt, below: 12pt, breakable: false,
          sticky: item.id == active.last().items.last().id)[
      #set text(10pt)
      #set par(leading: 6pt, linebreaks: "optimized")
      #grid(columns: (40pt, 1fr), align: left + top,
        small(item.date.slice(5)),
        grid(columns: (1fr,), row-gutter: 7.5pt,
          original(item.url, item.title, latin: true), text(x.note)))
    ]
  }
}
#v(1fr)
#block(breakable: false, width: 100%)[
  #for (key, status) in (("ok", "本周无新更"), ("seen", "已刊"), ("failed", "来源暂不可用"), ("filtered", "本周未入选")) {
    let names = d.depth.filter(g => g.items.len() == 0 and g.status == key).map(g => g.name)
    if names.len() > 0 {
      block(below: 5pt, text(8.5pt, fill: muted)[#status：#names.join(" · ")])
    }
  }
  #v(4pt)
  #disclosure()
]

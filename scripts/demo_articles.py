"""Original parallel copy. Every issuer, desk and news event here is fictional."""

# Trading day, invented desk, title and summary in both languages.
NEWS = (
    ("Macro, Central Banks & Global Policy", "宏观与央行", (
        (18, "Cash Office", "现金局", "Cash auction adds a late settlement window",
         "The clearing office added a 30-minute session for dealers that miss the afternoon cutoff.",
         "现金拍卖增设尾盘交收时段", "清算机构把下午截止时间之后的半小时留给错过首轮交收的交易商。"),
        (17, "Aster Desk", "星湾金管局", "Aster extends collateral eligibility to shorter bills",
         "Bills with seven days left to maturity can now back overnight borrowing at the same haircut.",
         "星湾放宽短票抵押期限限制", "剩余期限低至七天的票据可用于隔夜融资，抵押折扣率与此前一致。"),
        (16, "Civic Ledger", "市政账簿", "Tax receipts lift the cash balance by $62.4bn",
         "Corporate payments cleared on Wednesday, a day before the planned municipal transfer.",
         "企业缴税推高财政账户余额", "企业税款周三入账，财政余额增加624亿美元，市政拨款安排在次日。"),
        (15, "Window Log", "资金窗口", "Overnight repo use peaks at $8.75bn",
         "The facility settled three batches on Tuesday. The last batch accounted for nearly half of demand.",
         "隔夜回购工具用量升至周内峰值", "周二三批操作合计成交87.5亿美元，最后一批接近当日需求的一半。"),
    )),
    ("US Equities & Technology", "美股与科技算力", (
        (18, "Tern Grid", "燕湾电网", "Tern Grid awards a two-stage transformer order",
         "The first 24 units are due in March. A second batch requires a separate site approval.",
         "燕湾电网签订分批变压器订单", "首批24台计划在明年三月交付，第二批仍需取得单独的场地批复。"),
        (17, "Mirror Lake", "镜湖光联", "Optical test line clears its first customer audit",
         "Mirror Lake qualified two connector designs and kept the third in thermal cycling tests.",
         "镜湖光联试验线通过首轮客户审核", "两款连接器通过验证，第三款仍在进行温度循环测试。"),
        (16, "Kite Mill", "纸鸢制造", "Kite Mill shifts packaging orders to the night shift",
         "A second crew will run three lines while the main plant replaces its cooling equipment.",
         "纸鸢制造将封装订单转入夜班", "主厂更换冷却设备期间，增设的夜班团队将接手三条产线。"),
        (14, "Grove Rack", "栖木机柜", "Grove Rack revises the delivery terms on server leases",
         "Rent will start at grid connection, replacing the factory shipment date.",
         "栖木机柜更改服务器租赁起算日", "新合同以机柜接通电网的日期计租，原合同从设备出厂日开始计费。"),
    )),
    ("China & Hong Kong", "中国与港股政策与产业", (
        (18, "Bay Link", "湾桥结算", "Bay Link opens a second cross-border clearing cycle",
         "The afternoon cycle covers local-currency invoices from 18 exporters in the pilot.",
         "湾桥结算增开跨境清算批次", "新增的午后批次覆盖试点中18家出口企业的本币发票。"),
        (17, "Reed Port", "芦港码头", "Reed Port opens its rail spur to battery cargo",
         "The line can handle 36 containers per train and replaces a truck transfer at the east gate.",
         "芦港铁路专线开始承运电池货柜", "每列可装载36个集装箱，货物可省去东门的公路转运环节。"),
        (15, "Jade Kiln", "青釉窑业", "Jade Kiln restarts its second furnace",
         "The producer will run at half capacity for two weeks before accepting new export orders.",
         "青釉窑业重启第二座窑炉", "复产后先以一半负荷运行两周，完成验收后再接新增出口订单。"),
        (14, "Orchid Bond", "兰屿债市", "Orchid pilots same-day settlement on short notes",
         "The first three issuers signed up for delivery versus payment before the local close.",
         "兰屿短票市场试行当日交割", "首批三家发行人签约参加试点，在本地收盘前完成券款对付。"),
    )),
    ("Rates, FX & Commodities", "债市、汇率与大宗商品", (
        (18, "Curve Book", "曲线簿", "Short yields fall while the long end edges up",
         "The two-year yield fell 9 bp to 3.74% as the ten-year rose 2 bp to 4.21%.",
         "短端收益率回落而长端小幅上行", "两年期收益率下行9个基点至3.74%，十年期上行2个基点至4.21%。"),
        (17, "Sound Oil", "海峡油运", "Sound Oil restores loadings at its western berth",
         "The pipeline operator brought back two daily cargo slots after a pressure test.",
         "海峡油运恢复西泊位装船", "管道运营商完成压力测试后，恢复了每天两个装船时段。"),
        (16, "Gold Vault", "金库周讯", "Refiners cut the lead time for standard bars",
         "A second assay desk reduced the average wait for certified bars from six days to four.",
         "标准金条交付周期缩短", "第二个检验台投入使用后，认证金条的平均等候时间从六天降至四天。"),
        (15, "FX Net", "汇兑网", "Importers bring forward currency purchases",
         "A group of 28 manufacturers booked a third of next month's dollar needs before midweek.",
         "进口商提前锁定部分购汇需求", "参与样本的28家制造商在周中前锁定了下月约三分之一的美元需求。"),
    )),
    ("Macro, Central Banks & Global Policy", "地缘、监管与市场异动快讯", (
        (18, "Delta Gate", "三角洲船闸", "Delta Gate lifts draft limits on the north channel",
         "The authority restored full-depth access after an inspection of both flood barriers.",
         "三角洲北航道解除吃水限制", "管理部门完成两座防洪闸的检查，恢复北航道的全水深通航。"),
        (17, "Port Board", "海运理事会", "Port Board grants a grace period for new cargo codes",
         "Shippers may use either set of classifications for six weeks while customs systems migrate.",
         "海运理事会延长货物编码过渡期", "海关系统迁移期间，新旧两套分类编码可并行使用六周。"),
        (16, "Alloy Desk", "合金通报", "Alloy shipments qualify for a shared inspection",
         "Two trade zones agreed to accept one laboratory certificate for each consignment.",
         "两地互认合金出口检测证书", "两个贸易区达成协议，同一批次合金只需出具一份实验室证书。"),
        (14, "Beacon Pool", "灯塔互保", "Beacon caps insurance cover on night sailings",
         "The new cap applies to unescorted voyages through the outer strait after sunset.",
         "灯塔互保下调夜航保额上限", "新上限适用于日落后通过外海峡且没有护航船只的航次。"),
    )),
)

# The same original research notes appear in both sample editions.
COLUMNS = (
    (18, "Settlement Notes", "交收手记", "When a tax receipt and a cash shortage share a date",
     "A dealer can end the day with spare cash and still pay up for an hour of funding. In this scenario, "
     "tax payments cleared before municipal transfers. The two batches explain why the daily funding peak "
     "looked sharper than the weekly change in reserves.",
     "日终有余款，为何盘中仍要借钱",
     "交易商即使收盘时还有余款，也可能为盘中一小时的头寸支付溢价。模拟账簿中，税款先划走，市政拨款随后才到账。两批资金的时间差让盘中融资压力远比周度准备金降幅显眼。"),
    (17, "Grid Economics", "电网成本簿", "A server on the loading dock earns no rent",
     "Grove Rack now bills from the grid connection date. That puts the cost of waiting for a transformer "
     "on the landlord. A full order book can coexist with a flat quarter for rental income.",
     "机柜已出厂，租金还没开始算",
     "栖木把计租日改为通电日，等待变压器的资金成本随之转到出租方。即使在手订单已排满，机柜从发货到通电的间隔拉长，当季确认的租金仍可能原地踏步。"),
    (16, "Harbor Ledger", "港口账簿", "A faster train can leave inventory unchanged",
     "Reed Port removed a truck transfer from the battery route. A laboratory certificate still gates "
     "customs clearance. The release time of the last document now matters more than the speed of the train.",
     "铁路提速后，库存会先降吗",
     "芦港省去了电池货柜的一次公路转运，海关放行仍要等待实验室证书。若证书在列车到站后才签发，新增运力只会让货物更早进入堆场。"),
    (15, "Curve Notebook", "曲线笔记", "Which maturity moved the spread?",
     "Nine of the eleven basis points of steepening came from the two-year yield. A borrower rolling "
     "a short note would see a lower benchmark. A ten-year issuer would pay a slightly higher one.",
     "期限利差的变动来自哪一端",
     "曲线走陡的十一个基点中，九个来自两年期收益率下行。短票借款人续作时面对的基准利率更低，发行十年期债券的企业却要承担略高的基准成本。"),
    (14, "Transit Review", "航运观察", "A reopened berth moves the queue inland",
     "Two loading slots returned at the western berth. If pipeline nominations stay fixed, fewer vessels "
     "will wait offshore but tanks upstream may still fill. Watch nominations alongside vessel counts.",
     "泊位重开之后，队伍排在哪里",
     "西泊位每天恢复两个装船时段。若管道排程不变，锚地等候的船只可能减少，上游储罐却依旧积满原油。对照管道排程和船期，才能分辨拥堵是否真正消退。"),
    (14, "Invoice Review", "账期观察", "One fewer night between a sale and a payment",
     "The new clearing cycle gives exporters another chance to receive cash before the local close. "
     "Only invoices filed after the first cutoff benefit. Their share of a firm’s sales sets the limit "
     "on how much working capital it can free up.",
     "一张发票能省下多少隔夜资金",
     "新增清算批次让出口商有机会在当日收盘前收到货款。只有错过首轮截止时间的发票才能受益。把这部分发票的金额与当天总销售额对照，就能估算企业最多可以少垫多少周转资金。"),
)

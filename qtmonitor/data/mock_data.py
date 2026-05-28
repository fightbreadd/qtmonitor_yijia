# mock_data.py — 模拟数据，用于 UI 调试，后续替换为真实 Redis/Mongo 数据

ORD_MSG_INLINE = {
    "SH600172": {
        "name": "黄河旋风",
        "uplimit": 11.23,
        "canceloff": False,
        "List50": [
            8262, 9779,   19,    5, 4553, 8766,  370, 4628, 9136, 6951,
            2499, 2776, 1439, 1395, 2909,   11,  749, 2269,   22,  570,
              13,  539,    3,    1,    1,    3,    1,  425,    1,    1,
               1,    1,   10,    1,   12,   30,  213, 2799,  158,   17,
              27,    1, 1718,  384,  256, 1418, 1403,  771,  651,    1,
        ],
        "usr_label": "用户: 源飞1号  370  1046  772  509  916  923",
        "fund": 4436208.00,
        "remain": 24830,
        "highlight_indices": [6],  # List50 中高亮的格子索引（370 所在位置）
        "stock_type": 7,
        "buy_ord_count": 0,
        "buy_ord_amount": 0.0,
        "threshold": 0.0,
    }
}

TRADE_HOLD = [
    {"usr": "UST（深市）",   "code": "601766", "codename": "长城证券", "sellable": 0,      "curvol": 108300, "value": 1050510.00, "cost": 10.09, "profit": -42237.01, "off": False},
    {"usr": "源飞1号（深市）","code": "601766", "codename": "长城证券", "sellable": 0,      "curvol": 98400,  "value": 954480.00,  "cost": 10.09, "profit": -38376.01, "off": False},
    {"usr": "源飞1号（沪市）","code": "600667", "codename": "太极实业", "sellable": 80900,  "curvol": 80900,  "value": 992643.00,  "cost": 12.27, "profit": 0,         "off": True},
    {"usr": "挚盟（深市）",   "code": "605009", "codename": "通光线缆", "sellable": 0,      "curvol": 23500,  "value": 545670.00,  "cost": 23.22, "profit": 0,         "off": False},
    {"usr": "挚盟（深市）",   "code": "601766", "codename": "长城证券", "sellable": 0,      "curvol": 76600,  "value": 743020.00,  "cost": 10.09, "profit": -29874.01, "off": False},
    {"usr": "挚盟（深市）",   "code": "000032", "codename": "深振业A",  "sellable": 0,      "curvol": 73900,  "value": 772255.00,  "cost": 10.45, "profit": 0,         "off": False},
    {"usr": "挚盟（沪市）",   "code": "603290", "codename": "泰晶科技", "sellable": 0,      "curvol": 1800,   "value": 97704.00,   "cost": 54.48, "profit": -358,      "off": False},
    {"usr": "挚盟（沪市）",   "code": "300745", "codename": "长电科技", "sellable": 0,      "curvol": 7000,   "value": 386680.00,  "cost": 54.95, "profit": 2032,      "off": False},
    {"usr": "何晓凤（深市）", "code": "605009", "codename": "通光线缆", "sellable": 0,      "curvol": 48400,  "value": 1123848.00, "cost": 23.22, "profit": 0,         "off": False},
    {"usr": "何晓凤（深市）", "code": "601766", "codename": "长城证券", "sellable": 0,      "curvol": 159700, "value": 1549090.00, "cost": 10.09, "profit": -62283.01, "off": False},
]

PAST_HOLD = [
    {"usr": "UST（深市）",    "code": "300063", "codename": "宏川智慧", "sellable": 37500,  "curvol": 37500,  "value": 587625.00,   "cost": 15.28, "profit": 14775,    "off": True},
    {"usr": "UST（深市）",    "code": "002467", "codename": "天邦食品", "sellable": 384900, "curvol": 384900, "value": 1081569.00,  "cost": 2.84,  "profit": -11547,   "off": True},
    {"usr": "源飞1号（深市）","code": "300063", "codename": "宏川智慧", "sellable": 69604,  "curvol": 69604,  "value": 1090694.68, "cost": 14.61, "profit": 73780.24, "off": True},
    {"usr": "源飞1号（深市）","code": "002043", "codename": "安妮股份", "sellable": 44400,  "curvol": 44400,  "value": 532800.00,  "cost": 10.21, "profit": 79476,    "off": True},
    {"usr": "源飞1号（深市）","code": "002467", "codename": "天邦食品", "sellable": 349600, "curvol": 349600, "value": 982376.00,  "cost": 2.84,  "profit": -10488,   "off": True},
]

USR_ASSET = [
    {"usr": "苏劲(沪市)",    "avail_asset": 344,  "avail_fund": 55,  "free_pos": 1.00, "is_total": False},
    {"usr": "苏劲(深市)",    "avail_asset": 865,  "avail_fund": 270, "free_pos": 1.00, "is_total": False},
    {"usr": "苏劲(总可用)",   "avail_asset": 2093, "avail_fund": 325, "free_pos": None, "is_total": True,  "radio": "平衡"},
    {"usr": "付广南(沪市)",  "avail_asset": 119,  "avail_fund": 62,  "free_pos": 1.00, "is_total": False},
    {"usr": "付广南(深市)",  "avail_asset": 269,  "avail_fund": 67,  "free_pos": 1.00, "is_total": False},
    {"usr": "付广南(总可用)", "avail_asset": 606,  "avail_fund": 129, "free_pos": None, "is_total": True,  "radio": "平衡"},
    {"usr": "何晓凤(沪市)",  "avail_asset": 334,  "avail_fund": 0,   "free_pos": 1.00, "is_total": False},
    {"usr": "何晓凤(深市)",  "avail_asset": 496,  "avail_fund": 0,   "free_pos": 1.00, "is_total": False},
    {"usr": "何晓凤(总可用)", "avail_asset": 1660, "avail_fund": 0,   "free_pos": None, "is_total": True,  "radio": "平衡"},
    {"usr": "挚盟(沪市)",    "avail_asset": 423,  "avail_fund": 125, "free_pos": 1.00, "is_total": False},
    {"usr": "挚盟(深市)",    "avail_asset": 565,  "avail_fund": 108, "free_pos": 1.00, "is_total": False},
    {"usr": "挚盟(总可用)",   "avail_asset": 1743, "avail_fund": 233, "free_pos": None, "is_total": True,  "radio": "平衡"},
]

BUY_ORDIN = [
    {"usr": "付广南（沪市）", "codename": "黄河旋风", "notradevol": 37000, "order_time": "14:12:12",
     "state": "已报", "price": 10.76, "local_id": "100047", "cancelable": True},
]

SELL_ORDIN = [
    {"usr": "挚盟（沪市）",  "codename": "龙芯中科", "notradevol": 1100, "total_vol": 1100, "order_time": "14:10:01",
     "state": "全部成交", "price": 175, "local_id": "100082", "cancelable": False},
    {"usr": "付广南（沪市）","codename": "龙芯中科", "notradevol": 600,  "total_vol": 600,  "order_time": "14:10:05",
     "state": "全部成交", "price": 175, "local_id": "100054", "cancelable": False},
    {"usr": "苏劲（沪市）",  "codename": "龙芯中科", "notradevol": 1500, "total_vol": 1500, "order_time": "14:10:08",
     "state": "全部成交", "price": 175, "local_id": "100070", "cancelable": False},
    {"usr": "付广南（沪市）","codename": "兴福电子", "notradevol": 1500, "total_vol": 0,    "order_time": "14:12:30",
     "state": "已报",    "price": 80.72, "local_id": "100052", "cancelable": True},
]

SELL_STOCK = {
    "name": "太极实业",
    "code": "600667",
    "uplimit": 12.27,
    "current": 10.04,
}

USER_INFO = {
    "username": "源飞1号",
    "total_avail": 1466,
    "total_margin": 0,
    "total_asset": 9270,
}

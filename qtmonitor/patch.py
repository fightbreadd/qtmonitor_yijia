import re, os

BASE = os.path.expanduser('~/qtmonitor')

# ── 1. right_panel.py: 删除"行情"按钮 ──────────────────────────
path = f'{BASE}/ui/right_panel.py'
with open(path) as f:
    src = f.read()

# 删除 btn_market 4行定义
src = re.sub(
    r'        btn_market = QPushButton\("行情"\)\n'
    r'        btn_market\.setObjectName\("tabBtn"\)\n'
    r'        btn_market\.setProperty\("active", "false"\)\n'
    r'        btn_market\.setFixedHeight\(34\)\n',
    '',
    src
)
# 删除 stlay.addWidget(btn_market)
src = src.replace('        stlay.addWidget(btn_market)\n', '')

with open(path, 'w') as f:
    f.write(src)
print('right_panel.py: 行情按钮已删除')

# ── 2. live_data.py: 昨持仓改为 userposition where init_vol > 0 ──
path = f'{BASE}/data/live_data.py'
with open(path) as f:
    src = f.read()

old_past = '''    # ── PAST_HOLD（昨持仓，来自 Front_Info.PastHold）──────────────
    pos_cost_map = {
        (d['account_id'], d['code']): d.get('cost_pr', 0.0)
        for d in ust['pos_cost'].find()
    }
    PAST_HOLD = []
    for doc in fi['PastHold'].find():
        acc_id = doc.get('acc_id')
        name   = doc.get('Name', '未知')
        for code, vol in doc.get('HoldDict', {}).items():
            last = _last_pr(r, code)
            cost = pos_cost_map.get((acc_id, code), 0.0)
            PAST_HOLD.append({
                'usr':      name,
                'code':     code,
                'codename': stocks.get(code, {}).get('name', code),
                'sellable': vol,
                'curvol':   vol,
                'value':    round(vol * last, 2),
                'cost':     round(cost, 2),
                'profit':   round((last - cost) * vol, 2) if cost else 0,
                'off':      True,
            })'''

new_past = '''    # ── PAST_HOLD（昨持仓：userposition 中 init_vol > 0 的持仓）──
    PAST_HOLD = []
    for d in ust['userposition'].find({'init_vol': {'$gt': 0}}):
        code    = d['code']
        market  = d.get('market', 2)
        last    = _last_pr(r, code)
        init_vol = d.get('init_vol', 0)
        cost_pr  = d.get('cost_pr', 0.0)
        PAST_HOLD.append({
            'usr':      _usr(_acct_name(d['account_id']), market),
            'code':     code,
            'codename': stocks.get(code, {}).get('name', code),
            'sellable': init_vol,
            'curvol':   init_vol,
            'value':    round(init_vol * last, 2),
            'cost':     round(cost_pr, 2),
            'profit':   round((last - cost_pr) * init_vol, 2),
            'off':      (sell_status.get(code, 0) == 0),
        })'''

if old_past in src:
    src = src.replace(old_past, new_past)
    with open(path, 'w') as f:
        f.write(src)
    print('live_data.py: 昨持仓数据源已更新')
else:
    print('live_data.py: 未找到旧代码块，请检查')

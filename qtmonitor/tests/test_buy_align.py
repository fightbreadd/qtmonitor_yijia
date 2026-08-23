"""买入界面对齐 Web 终端的 mock 测试：不连真实 Redis/Mongo，不推真实队列。

运行：venv/bin/python tests/test_buy_align.py
"""
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FakeRedis:
    """内存版 Redis，支持本测试用到的命令子集。"""
    def __init__(self):
        self.store = {}
        self.sets = {}

    def get(self, k):
        return self.store.get(k)

    def set(self, k, v):
        self.store[k] = v

    def delete(self, k):
        self.store.pop(k, None)

    def sadd(self, k, *vals):
        self.sets.setdefault(k, set()).update(vals)

    def srem(self, k, *vals):
        self.sets.setdefault(k, set()).difference_update(vals)

    def smembers(self, k):
        return self.sets.get(k, set())

    def hget(self, k, f):
        return self.store.get(f'{k}|{f}')

    def hset(self, k, f, v):
        self.store[f'{k}|{f}'] = v

    def pipeline(self):
        return FakePipe(self)


class FakePipe:
    def __init__(self, r):
        self.r = r
        self.ops = []

    def get(self, k):
        self.ops.append(('get', k))
        return self

    def set(self, k, v):
        self.ops.append(('set', k, v))
        return self

    def watch(self, k):
        return self

    def multi(self):
        return self

    def execute(self):
        out = []
        for op in self.ops:
            if op[0] == 'get':
                out.append(self.r.get(op[1]))
            elif op[0] == 'set':
                self.r.set(op[1], op[2])
                out.append(True)
        self.ops = []
        return out


fake_quote = FakeRedis()
fake_ctrl = FakeRedis()
sent = []

import data.db_client as dbc
dbc.make_redis_quote = lambda decode_responses=True: fake_quote
dbc.make_redis_ctrl = lambda: fake_ctrl

import data.ctrl as ctrl_mod
ctrl_mod._r_ctrl = fake_ctrl
fake_ctrl.lpush = lambda k, v: sent.append(json.loads(v))
fake_ctrl.rpush = lambda k, v: None
fake_ctrl.expire = lambda *a: None
ctrl_mod._r_usercmd = fake_ctrl

from data import board_strategy as bs
from data import priced_buy as pb
from data import buy_task as bt
bs._r = fake_quote
pb._r = fake_quote

FAILED = []

def check(name, cond, detail=''):
    if cond:
        print(f'  PASS {name}')
    else:
        FAILED.append(name)
        print(f'  FAIL {name} {detail}')


# ══ 1. priced_buy ═══════════════════════════════════════════════
print('== priced_buy ==')
fake_quote.store.clear(); fake_quote.sets.clear(); sent.clear()

info = pb.create_card('600519', [3, 22])
e = json.loads(fake_quote.get('command_status:manual_buy:600519'))
check('创建态 status=3', all(x['status'] == 3 for x in e) and len(e) == 2)
check('活跃集合', '600519' in fake_quote.smembers('command_status_manual_buy_codes'))

# 股数换算：50万 @ 19.11 → floor(50*10000/19.11/100)*100 = 26100*100?
v = pb.amount_to_vol(50, 19.11)
check('amount_to_vol 向下取整百位', v == int(50 * 10000 / 19.11 / 100) * 100, f'got {v}')
check('amount_to_vol 非法输入=0', pb.amount_to_vol('x', 19.11) == 0 and pb.amount_to_vol(50, 0) == 0)

cmds = pb.manual_buy('600519', '贵州茅台', 19.11, {3: 50, 22: 30}, push=True)
check('手动买入每账户一条', len(cmds) == 2 and len(sent) == 2)
c0 = cmds[0]
check('手动买入指令字段', c0['strategy'] == 1 and c0['type'] == 1 and c0['auto'] == 0
      and c0['open'] == 1 and c0['name'] == '贵州茅台' and c0['price'] == 1911, str(c0))

sent.clear()
cmds = pb.start_fix_time('600519', 1500.0, 2000, 3000, 1, {3: 100}, push=True)
c0 = cmds[0]
check('定时定量指令字段', c0['strategy'] == 1 and c0['type'] == 2 and c0['auto'] == 0
      and c0['open'] == 1 and c0['price'] == 150000 and c0['each_vol'] == 2000
      and c0['interval_ms'] == 3000 and c0['follow'] == 1, str(c0))
e = {x['account_id']: x for x in json.loads(fake_quote.get('command_status:manual_buy:600519'))}
check('启动后 status=1 且 params 保存', e[3]['status'] == 1 and e[3]['params']['buy_type'] == 2)
check('22 仍是创建态', e[22]['status'] == 3)

sent.clear()
cmds = pb.stop_fix_time('600519', [3], push=True)
check('停止指令 open=0', cmds[0]['open'] == 0 and cmds[0]['type'] == 2)
e = {x['account_id']: x for x in json.loads(fake_quote.get('command_status:manual_buy:600519'))}
check('停止后 status=2 保留 params', e[3]['status'] == 2 and 'params' in e[3])

pb.delete_card('600519')
check('全删后 key 清除', fake_quote.get('command_status:manual_buy:600519') is None)
check('全删后移出活跃集合', '600519' not in fake_quote.smembers('command_status_manual_buy_codes'))

# ══ 2. buy_task 双格式 + 批量 ═══════════════════════════════════
print('== buy_task ==')
fake_ctrl.store.clear(); fake_quote.store.clear(); sent.clear()

# 旧格式优先
fake_ctrl.set('SH3StopBuy', '2')
fake_quote.set('StopBuy:1:3', '3')
st = bt.get_auto_buy_status([3])
check('旧格式@ctrl 优先', st['3_1']['value'] == 2, str(st['3_1']))
check('无 key 市场为 None', st['3_2']['value'] is None)

bt.toggle_auto_buy(3, 1, 0)
check('toggle 写四种 key',
      fake_ctrl.get('SH3StopBuy') == '2' and fake_ctrl.get('StopBuy:1:3') == '2'
      and fake_quote.get('SH3StopBuy') == '2' and fake_quote.get('StopBuy:1:3') == '2')
check('toggle 指令格式', sent[-1]['strategy'] == 1 and sent[-1]['type'] == 10
      and sent[-1]['open'] == 0 and sent[-1]['market'] == 1, str(sent[-1]))

sent.clear()
bt.batch_toggle_auto_buy([3, 22, 33], 2, 1)
check('批量写 key', fake_ctrl.get('SZ22StopBuy') == '3' and fake_quote.get('StopBuy:2:33') == '3')
check('批量只推一条聚合指令', len(sent) == 1 and sent[0]['account_ids'] == [3, 22, 33]
      and sent[0]['type'] == 10 and sent[0]['open'] == 1, str(sent))

# ══ 3. board_strategy mark_ordered / task_params ════════════════
print('== board_strategy ==')
fake_quote.store.clear(); fake_quote.sets.clear(); sent.clear()

fake_quote.set('command_status:auto_buy:002548', json.dumps([
    {'account_id': 3, 'status': 1,
     'params': {'task_id': 100100001, 'board_type': 1, 'str_vol': 100,
                'b1vol_enable': 1, 'b1vol_sec': 5, 'b1vol_wan': 50}},
]))
fake_quote.sadd('command_status_auto_buy_codes', '002548')
fake_quote.set('stg_task:100100001', json.dumps({
    'task_id': 100100001, 'user_id': 1001, 'code': '002548', 'account_id': 3,
    'params': {'task_id': 100100001, 'board_type': 1, 'str_vol': 100,
               'b1vol_enable': 1, 'b1vol_sec': 5, 'b1vol_wan': 50},
}))
# stock_static 供涨停价换算（10.0 → 50万=50000股）
fake_quote.set('stock_static:2:002548',
               json.dumps({'code': '002548', 'name': 'X', 'market': 2, 'uplimit': 10.0}))

task = bs.get_running_task('002548')
check('get_running_task', task and task[1] == 100100001)

snap = bs.get_task_params(100100001)
check('get_task_params 校验 user_id', snap.get('code') == '002548')
check('get_task_params 其他用户为空', bs.get_task_params(999) == {})

cmds = bs.update_task_params('002548', 100100001, {'b1vol_sec': 1200, 'b1vol_wan': 100}, push=True)
snap = json.loads(fake_quote.get('stg_task:100100001'))
check('stg_task 更新撤单参数', snap['params']['b1vol_sec'] == 1200 and snap['params']['b1vol_wan'] == 100)
check('stg_task 保留买入参数', snap['params']['str_vol'] == 100 and snap['params']['board_type'] == 1)
e = json.loads(fake_quote.get('command_status:auto_buy:002548'))
check('command_status 同步 params', e[0]['params']['b1vol_sec'] == 1200)
c0 = cmds[0]
check('参数更新指令 strategy=4,type=1,auto=1', c0['strategy'] == 4 and c0['type'] == 1
      and c0['auto'] == 1 and c0['task_id'] == 100100001 and c0['b1vol_sec'] == 1200
      and c0['b1vol'] == 100000, str(c0))  # 100万 @ 涨停10元 = 10万股

bs.mark_ordered('002548')
check('mark_ordered 清 key', fake_quote.get('command_status:auto_buy:002548') is None)
check('mark_ordered 移出集合', '002548' not in fake_quote.smembers('command_status_auto_buy_codes'))
bs.mark_ordered('002548')  # 幂等
check('mark_ordered 幂等', True)

print()
if FAILED:
    print(f'FAILED: {FAILED}')
    sys.exit(1)
print('ALL TESTS PASSED')

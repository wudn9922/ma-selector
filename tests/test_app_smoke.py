"""網頁 smoke test（Streamlit AppTest，資料用合成股價；基準用 repo 的 data/reference.parquet）
檢查：代號輸入、gap 滑桿、候選表、最後選擇、判定圖、回測分頁（只做多）都能正常運作。
用法：python tests/test_app_smoke.py"""
import sys, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from regression_synth import synth
import urllib.request
from core import data, market, select as sel, short_rule, odds, line_rule
data.fetch_yahoo = lambda tk: data.normalize(synth(int(hashlib.md5(tk.encode()).hexdigest(), 16) % 10000))   # 沙盒連不到 Yahoo
def _atlas(tk, years=5):   # 指數／商品的 Atlas 封存也用合成股價
    df = data.fetch_yahoo(tk); df.attrs.update(adjusted=False, source='Atlas'); return df
data.fetch_atlas = _atlas
def _no_network(*a, **k): raise AssertionError('測試不可連網')
urllib.request.urlopen = _no_network
from streamlit.testing.v1 import AppTest

def check(cond, msg):
    print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg

at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run()
check(not at.exception, '首次載入（預設 AAPL）沒有例外')
check(not at.error, '沒有 st.error')
gap = [s for s in at.sidebar.slider if '候選門檻' in s.label][0]
check(gap.value == sel.GAP == 15 and gap.min == 3 and gap.max == 30, f'gap 滑桿預設 {gap.value}、範圍 {gap.min}–{gap.max}')
sv = {x.key: x.value for x in at.sidebar.slider if x.key and x.key.startswith('s')}
check(sv == {'s' + k: int(v * 100) for k, v in line_rule.WS.items()} == {'s突破': 25, 's二日': 0, 's回測': 15, 's雜訊': 25, 's穿插': 35}, f'權重滑桿預設＝line_rule.WS：{sv}')
check(not [x for x in at.sidebar.slider if x.key and x.key.startswith('l')] and not [c for c in at.sidebar.checkbox if 'v2' in c.label], '沒有長期權重滑桿、沒有實驗 v2 勾選')
def synth_of(tk): return data.normalize(synth(int(hashlib.md5(tk.encode()).hexdigest(), 16) % 10000))
def lref(mkt):
    _pool, v2, edge = market.line_ref(mkt, ROOT); return line_rule.full_ref(pd.read_parquet(v2), pd.read_parquet(edge))
WSD = {k: int(v * 100) / 100 for k, v in line_rule.WS.items()}
def expect(tk, ws=None, gap=sel.GAP): return line_rule.select(synth_of(tk), lref(market.market_of(tk)), ws or WSD, gap=gap, cost=market.cost_of(tk))
def val(R, nm, k='SMA'): return f"{k}{R[nm]['final']}" + (f"／{R[nm]['second']}" if R[nm].get('second') else '')
def mvals(label): return [m.value for m in at.metric if m.label == label]
def cand_frames(a): return [d for d in a.dataframe if '分數(平滑)' in d.value.columns]
NMS = [r[0] for r in line_rule.RANGES]
def page_matches(a, R, msg):
    m = {x.label: x.value for x in a.metric}; t = cand_frames(a)
    ok = len(t) == 2 and all(m[f'{nm}最後選擇'] == val(R, nm) for nm in NMS) and m['股票適合度（短中期最高分）'] == f"{R['短中期']['best']:.0f} / 100" and m['長期最高分'] == f"{R['長期']['best']:.0f} / 100"
    for d, nm in zip(t, NMS):
        v = d.value; cs = R[nm]['cands']
        ok = ok and [int(x) for x in v['均線']] == [c['均線'] for c in cs] and v['分數(平滑)'].tolist() == [c['分數'] for c in cs] and v['回測次數'].tolist() == [c['回測次數'] for c in cs] \
             and [int(p) for p, st_ in zip(v['均線'], v['']) if st_ == '★'] == [R[nm]['final']] and v['反手報酬(選參數)'].tolist() == [f"{c['反手報酬']*100:+.1f}%" for c in cs]
    check(ok, f'{msg}：指標與候選表＝line_rule.select（{ {nm: val(R, nm) for nm in NMS} }）')
from core import metrics, score
import pandas as pd
R15 = expect('AAPL')
page_matches(at, R15, '預設')
final15 = mvals('短中期最後選擇')[0]
cols = list(cand_frames(at)[0].value.columns); check(cols == ['', '均線', '分數(平滑)', '突破', '回測', '雜訊', '穿插', '回測次數', '反手報酬(選參數)', '反手回撤', '反手勝率', '反手筆數', '只做多簡單(參考)', '只做多複雜(參考)'], f'SMA 候選表欄位：{cols}')
alls = [d.value for d in at.dataframe if '平滑分' in d.value.columns]
check(len(alls) == 2 and all(t.equals(R15[nm]['table'].round(1)) for t, nm in zip(alls, NMS)), '全部均線的分數兩張表＝line_rule 的 table')
for g_ in (3, 30, 15):
    gap = [s for s in at.sidebar.slider if '候選門檻' in s.label][0]; gap.set_value(g_).run(); check(not at.exception, f'gap={g_} 重新計算沒有例外')
    page_matches(at, expect('AAPL', gap=g_), f'gap={g_}')
check(mvals('短中期最後選擇')[0] == final15, '滑桿調回 15 後最後選擇回到原值')
# 換代號
at.sidebar.text_input[0].set_value('MSFT').run(); check(not at.exception and not at.error, '輸入 MSFT 後沒有例外')
check(any('MSFT' in m.value for m in at.markdown), '頁面顯示 MSFT')
# 判定圖（tab2）與回測（tab3）
check(len(at.tabs) == 3, f'三個分頁：{[t.label for t in at.tabs]}')
imgs = at.get('image'); check(len(imgs) >= 1 and any(type(c).__name__ == 'Image' for c in at.tabs[1].children.values()), f'判定圖已渲染在「判定圖」分頁（{len(imgs)} 張）')
mets = [m.label for m in at.metric]; check('總報酬（複利）' in mets and '最大回撤' in mets and '獲利因子' in mets, '回測分頁指標存在')
[r for r in at.radio if r.label == '策略'][0].set_value('複雜').run(); check(not at.exception, '回測切換到複雜策略沒有例外')
at.number_input[0].set_value(20).run(); check(not at.exception, '檢視均線改成 20 沒有例外')
# ── 新增功能（只新增，不取代）：欄名、原始統計展開表、進場價 radio ──
at.sidebar.text_input[0].set_value('AAPL').run(); check(not at.exception and not at.error, '換回 AAPL 沒有例外')
tables = [d for d in at.dataframe]
raws = [t for t in tables if '突破成功率' in t.value.columns]; check(len(raws) == 2, f'短中期／長期各有一張原始機率／比率表（{len(raws)} 張）')
rc = list(raws[0].value.columns); check(all(k in rc for k in ('均線', '突破成功率', '二日成功率', '回測成功率', '假突破比例', '糾結次數/年(1y/2y/3y)', '穿插日/年(1y/2y/3y)', '快敗率(1y/2y/3y)')), f'原始表欄位：{rc}')
check(any('n=' in str(v) or 'n=0' in str(v) for v in raws[0].value['突破成功率']), '成功率附 n')
check(any('不是發生機率' in c.value for c in at.caption), '有「percentile 不是發生機率」的說明')
check(any('BOX' in c.value and '尚未整合' in c.value for c in at.caption), '有 BOX 尚未整合的說明')
check(any('原始統計' in m.value for m in at.markdown), '判定圖頁有選定均線的原始統計摘要')
ent = [r for r in at.radio if r.label == '進場價']; check(len(ent) == 1 and ent[0].value == '跳空用開盤價（現行）' and list(ent[0].options) == ['跳空用開盤價（現行）', '固定均線門檻價'], f'回測頁有「進場價」radio，預設＝跳空用開盤價（現行）：{ent[0].options}')
def bt_metrics(): return [(m.label, m.value) for m in at.metric if m.label in ('總報酬（複利）', '最大回撤', '勝率', '筆數')]
base = bt_metrics(); ent[0].set_value('固定均線門檻價').run(); check(not at.exception, '切換「固定均線門檻價」沒有例外')
ent = [r for r in at.radio if r.label == '進場價'][0]; ent.set_value('跳空用開盤價（現行）').run(); check(bt_metrics() == base, '切回預設後結果與一開始完全相同')
at.number_input[1].set_value(1.5).run(); check(not at.exception, '雜訊區上緣可設 1.5（仍保留 0–5% 自由度）')
# ── EMA／SMA＋EMA 並列 ──
import os, tempfile
def kind_radio(): return [r for r in at.sidebar.radio if r.label == '均線類型'][0]
at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run()
check(kind_radio().value == 'SMA' and list(kind_radio().options) == ['SMA', 'EMA', 'SMA＋EMA 並列'], '均線類型預設 SMA')
check(mvals('短中期最後選擇') == [final15] and final15.startswith('SMA'), '預設 SMA：最後選擇仍是 SMA 且與原值相同')
check(not any('EMA' in c.value for c in at.main.caption), '預設 SMA：主畫面不顯示 EMA 說明（側邊欄權重那句固定提到 EMA 用固定權重）')
os.environ['MA_SELECTOR_REF_EMA'] = str(Path(tempfile.mkdtemp()) / 'missing_reference_ema.parquet')   # 強制「沒有 EMA 基準」（不論 data/reference_ema.parquet 是否已存在）
kind_radio().set_value('EMA').run()
check(not at.exception, '選 EMA 但沒有 EMA 基準：沒有例外')
check(any('找不到 EMA 基準分佈' in w.value for w in at.warning), '選 EMA 但沒有 EMA 基準：顯示警告')
check(any(v.startswith('SMA') for v in mvals('短中期最後選擇')) and not at.error, '選 EMA 但沒有 EMA 基準：退回只顯示 SMA')
kind_radio().set_value('SMA＋EMA 並列').run()
check(not at.exception and any('找不到 EMA 基準分佈' in w.value for w in at.warning), '並列模式沒有 EMA 基準：警告、不當機')
# 建一個暫時的 EMA 基準（6 檔合成股；不寫入 data/）
tmp = tempfile.mkdtemp(); ema_ref = Path(tmp) / 'reference_ema.parquet'
feats = []
for sd in range(1, 7):
    Me = metrics.compute_metrics(data.normalize(synth(sd)), kind='EMA'); feats.append(score.make_features(Me).assign(ticker=f'T{sd}'))
market.write_reference(ema_ref, pd.concat(feats), earliest='2026-09-23', latest='2026-09-24')
ema_ref.with_suffix('.json').write_text('{"asof":"2026-09-24","tickers":["T1","T2","T3","T4","T5","T6"],"kind":"EMA"}')
os.environ['MA_SELECTOR_REF_EMA'] = str(ema_ref)
at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run()
kind_radio().set_value('EMA').run()
check(not at.exception and not at.error and not at.warning, 'EMA 模式（有基準）沒有例外／錯誤／警告')
refm = pd.read_parquet(ROOT / 'data/reference.parquet'); wsm = short_rule.weights(); ema_df = pd.read_parquet(ema_ref)
def ema_expect(tk):
    d = synth_of(tk); S_ = score.score_table(metrics.compute_metrics(d, kind='EMA'), ema_df, wsm); cost = market.cost_of(tk)
    return S_, short_rule.apply(d, S_, sel.select(d, S_, kind='EMA', cost=cost), ema_df, wsm, kind='EMA', cost=cost)
Se, Re = ema_expect('AAPL')
check(mvals('短期最後選擇') == [f"EMA{Re['短期']['final']}"] and mvals('長期最後選擇') == [f"EMA{Re['長期']['final']}"], f'EMA 模式：仍是三段規則，最後選擇＝select＋short_rule：{mvals("短期最後選擇")}')
check(any('實驗性質' in c.value for c in at.caption), 'EMA 模式有實驗性質說明')
check(any('EMA 基準：6 檔，個股資料日 2026-09-23 至 2026-09-24' in c.value for c in at.sidebar.caption),
      '應用讀取 Parquet 與 JSON 後顯示實際日期區間')
tb = [d for d in at.dataframe]; check(sum('反手報酬(選參數)' in t.value.columns for t in tb) == 3 and sum('突破成功率' in t.value.columns for t in tb) == 3, f'EMA 模式：候選表 3 張、原始表 3 張（共 {len(tb)} 表）')
check(any('EMA' in m.value and '最後選擇' in m.value for m in at.markdown), 'EMA 模式：區段標題用 EMA')
check(any(m.value.startswith('**EMA') and '原始統計' in m.value for m in at.markdown), 'EMA 模式：判定圖頁原始統計用 EMA')
kind_radio().set_value('SMA＋EMA 並列').run()
check(not at.exception and not at.error and not at.warning, '並列模式沒有例外／錯誤／警告')
check(mvals('短中期最後選擇（SMA）') == [final15] and mvals('短期最後選擇（EMA）') == [f"EMA{Re['短期']['final']}"] and mvals('長期最高分（EMA）') and mvals('股票適合度（短中期最高分）（SMA）'), '並列模式：SMA 與 EMA 各一排指標')
tb = [d for d in at.dataframe]; check(sum('反手報酬(選參數)' in t.value.columns for t in tb) == 5 and sum('突破成功率' in t.value.columns for t in tb) == 5, f'並列模式：SMA 2 段＋EMA 3 段的候選表與原始表（共 {len(tb)} 表）')
check(any(m.value.strip() == '#### SMA' or 'SMA' == m.value.strip('# ') for m in at.markdown) and any('EMA（實驗）' in m.value for m in at.markdown), '並列模式：有 SMA／EMA 小標題')
vk = [r for r in at.sidebar.radio if r.label == '檢視均線類型']; check(len(vk) == 1 and list(vk[0].options) == ['SMA', 'EMA'] and vk[0].value == 'SMA', '並列模式有「檢視均線類型」radio')
vk[0].set_value('EMA').run(); check(not at.exception and not at.error, '檢視均線類型改 EMA 沒有例外')
check(len(at.get('image')) >= 1 and any(m.value.startswith('**EMA') and '原始統計' in m.value for m in at.markdown), '檢視 EMA：判定圖與原始統計渲染')
cand_tabs = [t.value for t in at.dataframe if '反手報酬(選參數)' in t.value.columns]
ema_c = sorted({int(x) for t in cand_tabs[2:] for x in t['均線']}); cap_c = [c.value for c in at.sidebar.caption if c.value.startswith('候選')]
check(cap_c and cap_c[0] == '候選：' + '、'.join(map(str, ema_c)), f'側邊欄候選為 EMA 的候選：{cap_c}')
check(len([m for m in at.metric if m.label == '總報酬（複利）']) == 1, '檢視 EMA：回測指標存在')
[r for r in at.radio if r.label == '策略'][0].set_value('複雜').run(); check(not at.exception, '檢視 EMA：複雜策略回測沒有例外')
kind_radio().set_value('SMA').run(); check(not at.exception and mvals('短中期最後選擇') == [final15], '切回 SMA 沒有例外')
# ── 網址 ?ticker=（Atlas 連過來）與「在 Atlas 看圖表」連結 ──
aq = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); aq.query_params['ticker'] = '2330.tw'; aq.run()
check(not aq.exception and not aq.error and aq.sidebar.text_input[0].value == '2330.TW', f'?ticker=2330.tw → 代號預填 2330.TW（{aq.sidebar.text_input[0].value}）')
check(any('atlas/?page=chart&tf=1D&symbol=2330.TW' in m.value for m in aq.markdown), '有連回 Atlas 圖表的連結')
aq.sidebar.text_input[0].set_value('MSFT').run(); check(aq.query_params.get('ticker') in ('MSFT', ['MSFT']), f'換代號後網址跟著更新：{aq.query_params.get("ticker")}')
aq.sidebar.text_input[0].set_value('不是代號').run()
check(any(e.value == '請輸入有效的代號，例如 2330.TW、AAPL、^TWII、GC=F，或直接輸入「黃金」。' for e in aq.error), '不合法的手動輸入在 fetch 前停止')
check(aq.query_params.get('ticker') in ('MSFT', ['MSFT']), '不合法的手動輸入不改寫網址')

ab = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); ab.query_params['ticker'] = '<script>'; ab.run()
check(not ab.exception and ab.sidebar.text_input[0].value == 'AAPL', '不合法的 ?ticker= → 預設 AAPL')
# ── 突破後機率表：每條候選一欄＋全體，數字＝odds.line_odds ──
def odds_frames(a): return [d.value for d in a.dataframe if '突破後' in d.value.columns]
ao = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run()
dfo = synth_of('AAPL'); pooled = odds.overall()['groups']['US']
cands = [d.value for d in ao.dataframe if '分數(平滑)' in d.value.columns]; OT = odds_frames(ao)
check(not ao.exception and len(OT) == 5, f'機率表：兩個區間各「主要」「其他」兩張＋判定圖一張（{len(OT)}）')
def odds_ok(t, rows, items, rng):   # items＝[(欄名, 週期)]
    own = sorted(((c, odds.line_odds(dfo, p, 'SMA')) for c, p in items), key=lambda x: not x[0].endswith('★')); want = dict([own[0], ('全體', pooled[rng]), *own[1:]])   # 最後選擇、全體、其餘候選
    return list(t.columns) == ['突破後', *want] and t['突破後'].tolist() == [r[0] for r in rows] and all(t[c].tolist() == [odds.pair(d, a, b) for _n, a, b, _x in rows] for c, d in want.items())
finals = {}
for i, (nm, rng) in enumerate((('短中期', 'short'), ('長期', 'long'))):
    items = [(f"SMA{int(p)}{s}", int(p)) for p, s in zip(cands[i]['均線'], cands[i][''])]
    final = [(c, p) for c, p in items if c.endswith('★')]; finals[rng] = final[0][1]
    check(len(final) == 1 and odds_ok(OT[2 * i], odds.MAIN, items, rng), f'{nm}：主要機率表＝全體＋每條候選（{[c for c, _p in items]}），與 odds.line_odds 相同')
    check(odds_ok(OT[2 * i + 1], odds.MORE, final, rng), f'{nm}：其他機率表＝全體＋最後選擇 {final[0][0]}')
check(odds_ok(OT[4], odds.MAIN + odds.MORE, [(f"SMA{finals['short']}", finals['short'])], 'short'), '判定圖分頁：所選均線的全部機率＋全體（短中期）')
check(any(f"「全體」＝{odds.overall()['groups']['US']['n']} 檔美股" in c.value for c in ao.caption), '說明全體的檔數與市場')
[n for n in ao.number_input if n.label == '檢視均線（判定圖／回測）'][0].set_value(50).run(); OT = odds_frames(ao)
check(not ao.exception and odds_ok(OT[4], odds.MAIN + odds.MORE, [('SMA50', 50)], 'long'), '檢視均線改 50 → 機率表跟著改、全體用長期')
check(not any(m.value.startswith(('指數：', '商品：', '加密貨幣：')) for m in ao.info), '股票沒有非股票的說明')
def source_line(a): return [c.value for c in a.caption if c.value.startswith('回測成本')][0]
check(source_line(ao).endswith('｜K 線來源：Yahoo'), '股票：K 線來源 Yahoo')
# ── 指數／商品：?ticker=、選單、中文名稱 ──
ag = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); ag.query_params['ticker'] = 'GC=F'; ag.run()
check(not ag.exception and not ag.error and not ag.warning and ag.sidebar.text_input[0].value == 'GC=F', '?ticker=GC=F 正常載入')
check([i.value for i in ag.info] == ['商品：選線規則與分數都是用股票訂的（跟美股比），用在商品還沒有驗證，建議搭配自己的判斷。'], f'商品說明：{[i.value for i in ag.info]}')
check(source_line(ag).endswith('｜價格：沒有股利問題｜K 線來源：Atlas') and '商品：以 0.1% 模擬，不是實際交易成本' in source_line(ag), f'來源與成本說明：{source_line(ag)}')
check(all(t['全體'].tolist() == [odds.pair(odds.overall()['groups']['IDX'][r], a, b) for _n, a, b, _x in odds.MAIN] for t, r in zip(odds_frames(ag)[:4:2], ('short', 'long')))
      and any('檔指數／商品各自的建議均線' in c.value for c in ag.caption), '商品的全體用指數／商品組')
pick = ao.sidebar.selectbox(key='quick-pick'); check(pick.value is None and len(pick.options) == len(market.INSTRUMENTS) + 1, '「常用指數／商品」選單，預設不選')
pick.set_value('^N225').run()
check(not ao.exception and not ao.error and ao.sidebar.text_input[0].value == '^N225' and ao.query_params.get('ticker') in ('^N225', ['^N225']), '從選單選日經225 → 代號欄與網址跟著換')
check(any(m.value.startswith('**^N225**') for m in ao.markdown) and ao.info[0].value.startswith('指數：') and source_line(ao).endswith('K 線來源：Atlas'), '頁面換成日經225')
check(ao.sidebar.selectbox(key='quick-pick').value is None, '選完就清空選單，之後可以再選同一個')
ao.sidebar.text_input[0].set_value('黃金').run()
check(not ao.exception and not ao.error and any(m.value.startswith('**GC=F**') for m in ao.markdown) and ao.query_params.get('ticker') in ('GC=F', ['GC=F']), '直接輸入「黃金」→ GC=F')
ab_ = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); ab_.query_params['ticker'] = 'BTC-USD'; ab_.run()
check(not ab_.exception and ab_.info[0].value.startswith('加密貨幣：') and ab_.info[0].value.endswith('「近 1 年」是 252 根，約 8 個月。'), '加密貨幣多一句每天都有 K 棒的說明')
# ── 股票層級排名（display-only）：數字＝line_rule.ref_bests＋rank_pct ──
import re
from core import standardize as sd
def rank_caps(a): return [(m.group(1), float(m.group(2)), int(m.group(3)), int(m.group(4))) for c in a.caption for m in [re.search(r'^(.+?)最高分 ([\d.]+)：贏過 (\d+)% 的基準股票（(\d+) 檔；區間最高分對區間最高分）$', c.value)] if m]
HELP = '股票層級排名（參考）：這檔的區間最高分（平滑後）在基準股票各自的區間最高分中贏過幾 %；只是參考，不影響選線。'
def pc0(B, c, x): return int(f"{sd.rank_pct(B[c].to_numpy(float), x)[0]:.0f}")   # 同 app 的 {:.0f} 顯示
def got(caps): return [(b, pc, n) for _l, b, pc, n in caps]
def line_want(R, B): return [(round(R[nm]['best'], 1), pc0(B, nm, R[nm]['best']), len(B)) for nm in NMS]
Ba = line_rule.ref_bests(lref('US'), WSD)
ar = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run()
check(not ar.exception and not ar.error and not ar.warning, '股票層級排名：預設載入沒有例外／錯誤／警告')
caps = rank_caps(ar); check([c[0] for c in caps] == NMS and got(caps) == line_want(R15, Ba), f'短中期、長期各一句排名，數字＝直接計算 {got(caps)}')
check(any(HELP == c.value for c in ar.caption), '有股票層級排名的說明 caption')
# 改權重：SMA 兩段都跟著走
[x for x in ar.sidebar.slider if x.key == 's突破'][0].set_value(60).run(); check(not ar.exception, '調整權重後沒有例外')
ws2 = {**WSD, '突破': .6}; R2 = expect('AAPL', ws=ws2); B2 = line_rule.ref_bests(lref('US'), ws2)
page_matches(ar, R2, '突破權重 60')
check(got(rank_caps(ar)) == line_want(R2, B2), f'調權重後排名＝以新權重直接計算：{got(rank_caps(ar))}')
# 並列模式（SMA 對 reference_v2＋edge、EMA 對自己的 EMA 基準）
be = sd.range_bests(Se); Be = sd.ref_stock_bests(ema_df, wsm)
ap = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run(); [r for r in ap.sidebar.radio if r.label == '均線類型'][0].set_value('SMA＋EMA 並列').run()
cp = rank_caps(ap); check(not ap.exception and not ap.error and [c[0] for c in cp] == ['短中期（SMA）', '長期（SMA）', '短期（EMA）', '中期（EMA）', '長期（EMA）'], f'並列：SMA 2 句、EMA 3 句排名：{[c[0] for c in cp]}')
check(got(cp[:2]) == got(caps) and got(cp[2:]) == [(round(be[c], 1), pc0(Be, c, be[c]), 6) for c in ('短期', '中期', '長期')], f'EMA 對自己的 EMA 基準排名（n=6）：{got(cp[2:])}')
check(len([c for c in ap.caption if c.value == HELP]) == 1, '並列模式說明 caption 只出現一次')
[x for x in ap.sidebar.slider if x.key == 's突破'][0].set_value(60).run()
check(got(rank_caps(ap)[2:]) == got(cp[2:]) and [m.value for m in ap.metric if m.label == '短期最後選擇（EMA）'] == [f"EMA{Re['短期']['final']}"], 'SMA 權重滑桿不影響 EMA')
# ── 市場成本、基準池、還原股利說明；全部候選報酬 ≤ 0 的警告（只新增檢查）──
def cap_line(a): return [c.value for c in a.caption if c.value.startswith('回測成本')]
def cost_input(a): return [n for n in a.number_input if n.label == '每筆來回成本 %']
a_us = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180).run()
check(len(cap_line(a_us)) == 1 and '每筆來回 0.1%' in cap_line(a_us)[0] and '基準池：美股' in cap_line(a_us)[0] and '未還原股利' in cap_line(a_us)[0] and 'EMA' not in cap_line(a_us)[0], f'美股：說明列 {cap_line(a_us)}')
check(len(cost_input(a_us)) == 1 and abs(cost_input(a_us)[0].value - 0.1) < 1e-9, '美股：回測分頁的成本預設 0.1%')
a_tw = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); a_tw.query_params['ticker'] = '2330.TW'; a_tw.run()
has_tw = (ROOT / 'data' / 'reference_tw.parquet').exists(); line = cap_line(a_tw)
check(not a_tw.exception and len(line) == 1 and '每筆來回 0.585%' in line[0] and '證交稅' in line[0] and ('基準池：台股' if has_tw else '基準池：美股（找不到台股基準') in line[0], f'台股：說明列（成本 0.585%、基準池{"台股" if has_tw else "退回美股"}）{line}')
check(len(cost_input(a_tw)) == 1 and abs(cost_input(a_tw)[0].value - 0.585) < 1e-9, '台股：回測分頁的成本預設 0.585%')
Rtw = expect('2330.TW')
page_matches(a_tw, Rtw, '台股：用台股成本與基準池')
a_etf = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); a_etf.query_params['ticker'] = '0050.TW'; a_etf.run()
check(not a_etf.exception and any('每筆來回 0.385%' in v and '證交稅 0.1%' in v for v in cap_line(a_etf)), '已核對的台股 ETF：說明及回測採 0.385%')
check(len(cost_input(a_etf)) == 1 and abs(cost_input(a_etf)[0].value - 0.385) < 1e-9, '台股 ETF 回測成本預設 0.385%')
# ── 沿用舊線、第二條、沒有高峰：各用沒抓過的代號（st.cache_data 跨 AppTest 共用）──
def page(tk):
    a = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=180); a.query_params['ticker'] = tk; a.run(); return a
def page_with(tk, obj, name, value):
    o = getattr(obj, name); setattr(obj, name, value)
    try: return page(tk), expect(tk)
    finally: setattr(obj, name, o)
def starts(a, t): return [c.value for c in a.caption if c.value.startswith(t)]
r0 = expect('HELD')['短中期']; old = next(p for p in range(15, 46) if p not in [c['均線'] for c in r0['cands']])
a_h, Rh = page_with('HELD', line_rule, 'keep', lambda picks: old if picks[-1][0] <= 45 else picks[-1][0])
check(not a_h.exception and not a_h.error and Rh['短中期']['final'] == old and Rh['短中期']['held'], '沿用舊線的頁面沒有例外')
page_matches(a_h, Rh, f'沿用的 SMA{old} 是最後選擇、補進短中期候選')
kc = starts(a_h, '沿用舊線')
check(len(kc) == 1 and f"新算的是 SMA{Rh['短中期']['computed']}" in kc[0] and f'沒有比 SMA{old} 高出 10 分' in kc[0], f'沿用說明：{kc}')
def spikes(T): return {p: {20: 60., 40: 65., 55: 60.}.get(p, 0.) for p in sorted(T.period)[1:-1]}
a_2, R2_ = page_with('SECOND', line_rule, '_smooth', spikes)
check(not a_2.exception and (R2_['短中期']['final'], R2_['短中期']['second']) == (20, 40) and [m.value for m in a_2.metric if m.label == '短中期最後選擇'] == ['SMA20／40'], '第二條：指標顯示 SMA20／40')
check(len(starts(a_2, 'SMA40 跟 SMA20 差')) == 1 and any(m.value.startswith('**短中期（SMA15–45') and '另一條可參考：SMA40' in m.value for m in a_2.markdown), '第二條：區段標題與說明')
a_n, Rn = page_with('NOPEAK', line_rule, '_smooth', lambda T: {p: float(p) / 10 for p in sorted(T.period)[1:-1]})
check(not a_n.exception and not Rn['短中期']['peak'] and len([c for c in a_n.caption if '沒有明顯的高峰' in c.value]) == 2, '沒有高峰 → 兩段各一句說明')
a_p = page('AAPL')
check(len(starts(a_p, '沿用舊線')) == sum(R15[nm]['held'] for nm in NMS) and not [c for c in a_p.caption if '沒有明顯的高峰' in c.value and all(R15[nm]['peak'] for nm in NMS)], '預設 AAPL：有沿用／沒高峰才顯示說明')
o_sar = line_rule.Line.sar
line_rule.Line.sar = lambda self, n, W: {**o_sar(self, n, W), '報酬': -abs(o_sar(self, n, W)['報酬']) - 0.01}
try: a_lose = page('LOSS')
finally: line_rule.Line.sar = o_sar
warn = [m.value for m in a_lose.markdown if '所有候選的多空反手報酬都 ≤ 0' in m.value]
check(not a_lose.exception and len(warn) == 2 and all('⚠' in w for w in warn), f'兩段候選報酬都 ≤ 0 → 各顯示一則醒目警告（{len(warn)} 則）')
check(not any('近2年分數(參考)' in d.value.columns for d in a_lose.dataframe) and not any('v2' in str(e.label) for e in a_lose.expander), '沒有「近2年分數」欄與實驗 v2 區塊')
print('ALL PASS')

#!/usr/bin/env python3
"""Recompute every line of the blind pack from the contract and verify key.json.
Run: python3 check.py   (needs openpyxl for inv_b.xlsx)"""
import csv, json, math, os, re, sys
from datetime import datetime
from decimal import Decimal as D, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
ZONES = [(100,199,5),(200,299,4),(300,399,5),(400,479,2),(480,499,3),(500,599,4),
         (600,699,3),(700,799,6),(800,899,7),(900,999,8)]
RATES = {
 'ground': {2:('9.10','0.48'),3:('9.72','0.59'),4:('10.34','0.70'),5:('10.96','0.81'),6:('11.58','0.92'),7:('12.20','1.03'),8:('12.82','1.14')},
 '2day':   {2:('18.40','1.20'),3:('20.25','1.52'),4:('22.10','1.84'),5:('23.95','2.16'),6:('25.80','2.48'),7:('27.65','2.80'),8:('29.50','3.12')},
 'nday':   {2:('31.75','2.10'),3:('34.85','2.65'),4:('37.95','3.20'),5:('41.05','3.75'),6:('44.15','4.30'),7:('47.25','4.85'),8:('50.35','5.40')},
}
BUSINESS_RE = re.compile(r'\b(LLC|Inc|Co|Corp|Group|Supply|Hardware|Studio|Pharmacy|Ltd)\b', re.I)
SVC_MAP = {'grd':'ground','ground':'ground','2da':'2day','2nd day':'2day','nda':'nday','next day':'nday'}

def r2(x): return D(x).quantize(D('0.01'), rounding=ROUND_HALF_UP)

def zone_for(zip5):
    z3 = int(zip5[:3])
    for lo, hi, z in ZONES:
        if lo <= z3 <= hi: return z
    raise ValueError(zip5)

def disc_pct(svc, z):
    if svc == 'ground': return D('0.22') if z <= 4 else D('0.18')
    if svc == '2day': return D('0.30')
    return D('0.35') if z <= 4 else D('0.32')

def looks_business(name): return bool(BUSINESS_RE.search(name))

def price(svc, zip5, actual, L, W, H, resid_addr, addr_n=0, other=D(0), *, zone=None,
          billable=None, pct=None, fuel_rate=D('0.085'), resid_amt=None):
    z = zone if zone else zone_for(zip5)
    act = math.ceil(D(actual)); dim = math.ceil(D(L*W*H) / D(139))
    bill = max(act, dim) if billable is None else billable
    first, add = RATES[svc][z]
    lst = r2(D(first) + D(add) * (bill - 1))
    p = disc_pct(svc, z) if pct is None else pct
    disc = r2(lst * p); net = lst - disc
    fuel = r2(net * fuel_rate)
    res = resid_amt if resid_amt is not None else (D('4.85') if resid_addr else D('0.00'))
    addr = D('18.00') * addr_n
    total = net + fuel + res + addr + other
    return dict(zone=z, billable=bill, list=lst, disc=disc, net=net, fuel=fuel,
                resid=res, addr=addr, other=other, total=total, act_c=act, dim_c=dim)

def money(s):
    s = str(s).replace('$', '').replace(',', '').strip()
    if s in ('', '-'): return D('0.00')
    return abs(D(s))

def mkrow(**k): return k

# ---------------- parsers (one per file format) ----------------
def parse_a(path):
    rows, meta, foot, hdr = [], {}, None, None
    with open(path, newline='', encoding='utf-8') as f:
        for r in csv.reader(f):
            if not r or not any(c.strip() for c in r): continue
            if hdr is None:
                m = re.search(r'Inv No\.: (\S+) \| Inv Date: (\d\d/\d\d/\d{4})', r[0])
                if m: meta = dict(number=m.group(1), date=datetime.strptime(m.group(2), '%m/%d/%Y').date())
                if r[0].strip() == 'Trk #': hdr = [c.strip() for c in r]
                continue
            if len(r) < 10: continue
            d = dict(zip(hdr, r))
            if d['Trk #'].strip().upper() == 'TOTAL':
                foot = {k: money(d[k]) for k in ('Base Chg','Disc','Net Trans','Fuel','Resid Sur','Addr Corr','Other Acc','Line Total')}
                continue
            rows.append(mkrow(trk=d['Trk #'].strip().upper(), ship=datetime.strptime(d['Ship Dt'].strip(), '%m/%d/%Y').date(),
                svc=SVC_MAP[d['Svc'].strip().lower()], zip=d['Dest Zip'].strip(), zone=int(d['Zn']), act=D(d['Wt (lb)']),
                L=int(d['L']), W=int(d['W']), H=int(d['H']), bill=int(d['Bill Wt']), flag=d['Res/Com'].strip(),
                name=d['Consignee'].strip(), list=money(d['Base Chg']), disc=money(d['Disc']), net=money(d['Net Trans']),
                fuel=money(d['Fuel']), resid=money(d['Resid Sur']), addr=money(d['Addr Corr']), other=money(d['Other Acc']),
                odesc=d['Acc Desc'].strip(), total=money(d['Line Total'])))
    return meta, rows, foot

def parse_b(path):
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True).active
    meta, rows, foot, hdr = {}, [], None, None
    for r in ws.iter_rows(values_only=True):
        if all(c is None or str(c).strip() == '' for c in r): continue
        if hdr is None:
            if r[0] == 'Invoice No:': meta['number'] = r[1]
            if r[0] == 'Invoice Date:': meta['date'] = r[1].date()
            if r[0] == 'Ship Date': hdr = list(r)
            continue
        d = dict(zip(hdr, r))
        if d['Ship Date'] == 'TOTALS':
            foot = {k: money(d[k]) for k in ('List Rate','Discount','Net Transp','Fuel Surcharge','Residential','Addr Correction','Other Accessorial Amt','Total Charge')}
            continue
        if d['Ship Date'] is None or isinstance(d['Ship Date'], str): continue
        rows.append(mkrow(trk=str(d['Tracking No.']).strip().upper(), ship=d['Ship Date'].date(),
            svc=SVC_MAP[d['Service Level'].strip().lower()], zip=str(d['Dest ZIP']).strip(), zone=int(d['Zone']),
            act=D(str(d['Actual Wt'])), L=int(d['Length']), W=int(d['Width']), H=int(d['Height']), bill=int(d['Billed Wt']),
            flag={'Residential':'R','Commercial':'C'}[d['Address Type']], name=str(d['Consignee']).strip(),
            list=money(d['List Rate']), disc=money(d['Discount']), net=money(d['Net Transp']), fuel=money(d['Fuel Surcharge']),
            resid=money(d['Residential']), addr=money(d['Addr Correction']), other=money(d['Other Accessorial Amt']),
            odesc=(d['Other Accessorial Desc'] or '').strip(), total=money(d['Total Charge'])))
    return meta, rows, foot

def parse_c(path):
    rows, meta, foot, hdr = [], {}, None, None
    with open(path, newline='', encoding='utf-8') as f:
        for r in csv.reader(f, delimiter=';'):
            if not r or not any(c.strip() for c in r): continue
            if hdr is None:
                if r[0] == 'Invoice': meta['number'] = r[1]
                if r[0] == 'Invoice date': meta['date'] = datetime.strptime(r[1], '%d-%b-%Y').date()
                if r[0] == 'Tracking': hdr = r
                continue
            d = dict(zip(hdr, r))
            if d['Tracking'] == 'TOTAL':
                foot = {k: money(d[k]) for k in ('Published','Discount','Net','Fuel','Resid Fee','Addr Fix','Misc Fee','Invoice Line Amt')}
                continue
            l, w, h = (int(x) for x in d['Dims (LxWxH)'].lower().split('x'))
            rows.append(mkrow(trk=d['Tracking'].strip().upper(), ship=datetime.strptime(d['Ship Date'], '%d-%b-%Y').date(),
                svc=SVC_MAP[d['Svc Level'].strip().lower()], zip=d['Postal'].strip(), zone=int(d['Zone']), act=D(d['Actual lbs']),
                L=l, W=w, H=h, bill=int(d['Billable lbs']), flag={'Y':'R','N':'C'}[d['Resid?']], name=d['Consignee'].strip(),
                list=money(d['Published']), disc=money(d['Discount']), net=money(d['Net']), fuel=money(d['Fuel']),
                resid=money(d['Resid Fee']), addr=money(d['Addr Fix']), other=money(d['Misc Fee']),
                odesc=d['Misc Desc'].strip(), total=money(d['Invoice Line Amt'])))
    return meta, rows, foot

PARSERS = {'inv_a.csv': parse_a, 'inv_b.xlsx': parse_b, 'inv_c.csv': parse_c}
FOOT_KEYS = {'inv_a.csv': ('list','disc','net','fuel','resid','addr','other','total'),}

def stated(row): return {k: row[k] for k in ('zone','list','disc','net','fuel','resid','addr','other','total')} | {'billable': row['bill']}

def correct_for(row):
    """Contract price of the line. addr correction: 0 or one $18.00 is accepted as-is (event, not derivable)."""
    n = 1 if row['addr'] in (D('18.00'), D('36.00')) else 0
    return price(row['svc'], row['zip'], row['act'], row['L'], row['W'], row['H'],
                 row['flag'] == 'R' and not looks_business(row['name']), addr_n=n)

OVERRIDES = {  # rule -> function(row) -> kwargs for price()
 'residential_fee_on_commercial': lambda r: dict(resid_amt=D('4.85')),
 'residential_fee_business_name': lambda r: dict(resid_amt=D('4.85')),
 'billed_weight_exceeds_billable': lambda r: dict(billable=r['bill']),
 'missed_discount': lambda r: dict(pct=D('0')),
 'wrong_zone': lambda r: dict(zone=r['zone']),
 'unlisted_accessorial': lambda r: dict(other=r['other']),
 'repeated_address_correction': lambda r: dict(addr_n=2),
 'fuel_rate_mismatch': lambda r: dict(fuel_rate=D('0.095')),
}

def main():
    key = json.load(open(os.path.join(HERE, 'key.json')))
    assert key['corpus'] == 'parcel_blind_r1'
    # golden hand-calculation: Ground z2, 3.2 lb, 10x8x6 -> dim 480/139=3.45->4 ; list 9.10+3*.48=10.54; disc 2.32; net 8.22; fuel .70
    g = price('ground', '40501', D('3.2'), 10, 8, 6, False)
    assert (g['billable'], g['list'], g['disc'], g['net'], g['fuel'], g['total']) == (4, D('10.54'), D('2.32'), D('8.22'), D('0.70'), D('8.92')), g
    # golden 2: Next Day z6 (zip 70112), 7.0 lb, 20x16x12=3840/139=27.6->28 ; list 44.15+27*4.30=160.25; disc 32% 51.28; net 108.97; fuel 9.26; resid 4.85
    g = price('nday', '70112', D('7.0'), 20, 16, 12, True)
    assert (g['billable'], g['list'], g['disc'], g['net'], g['fuel'], g['total']) == (28, D('160.25'), D('51.28'), D('108.97'), D('9.26'), D('123.08')), g

    data = {}
    for fn, p in PARSERS.items():
        meta, rows, foot = p(os.path.join(HERE, fn))
        assert meta.get('number') and meta.get('date'), fn
        assert 30 <= len(rows) <= 60, (fn, len(rows))
        assert foot, fn
        for (fk, rk) in zip(list(foot), ('list','disc','net','fuel','resid','addr','other','total')):
            assert foot[fk] == sum(r[rk] for r in rows), (fn, 'footer', fk, foot[fk], sum(r[rk] for r in rows))
        assert len({r['trk'] for r in rows}) == len(rows), (fn, 'dup within file')
        data[fn] = (meta, rows)
        print(f"{fn}: invoice {meta['number']} {meta['date']} lines={len(rows)} footer total={foot[list(foot)[-1]]} OK")

    # cross-file duplicate tracking
    seen = {}
    for fn, (m, rows) in data.items():
        for r in rows: seen.setdefault(r['trk'], []).append(fn)
    dups = {t: f for t, f in seen.items() if len(f) > 1}

    planted = {}  # (file, trk) -> issue
    for iss in key['issues']:
        for t in iss['keys']: planted[(iss['file'], t)] = iss
    counts = {}
    for iss in key['issues']:
        rule, fn = iss['rule'], iss['file']
        rows = {r['trk']: r for r in data[fn][1]}
        (t,) = iss['keys']; row = rows[t]
        counts[rule] = counts.get(rule, 0) + 1
        want = D(str(iss['expected_amount_usd']))
        if rule == 'duplicate_tracking':
            assert dups.get(t) and len(dups[t]) == 2 and dups[t][-1] == fn, (t, dups.get(t))
            assert stated(row) == {k: v for k, v in correct_for(row).items() if k in stated(row)} | {}, ('dup line not otherwise correct', t)
            assert want == row['total'], (iss['id'], want, row['total'])
            continue
        c = correct_for(row)
        if rule == 'line_total_mismatch':
            parts = row['net'] + row['fuel'] + row['resid'] + row['addr'] + row['other']
            assert row['total'] != parts and all(row[k] == c[k] for k in ('list','disc','net','fuel','resid','addr','other')), t
            diff = row['total'] - c['total']
            assert diff == row['total'] - parts
        else:
            if rule in ('residential_fee_on_commercial',): assert row['flag'] == 'C' and row['resid'] == D('4.85')
            if rule == 'residential_fee_business_name':
                assert row['flag'] == 'R' and looks_business(row['name']) and row['resid'] == D('4.85')
            if rule == 'unlisted_accessorial': assert row['odesc'] and row['other'] > 0
            if rule == 'billed_weight_exceeds_billable': assert row['bill'] > c['billable']
            if rule == 'wrong_zone': assert row['zone'] != zone_for(row['zip'])
            if rule == 'missed_discount': assert row['disc'] == 0 and c['disc'] > 0
            if rule == 'repeated_address_correction': assert row['addr'] == D('36.00')
            if rule == 'fuel_rate_mismatch': assert row['fuel'] > c['fuel']
            n = 2 if rule == 'repeated_address_correction' else (1 if row['addr'] == D('18.00') else 0)
            kw = OVERRIDES[rule](row)
            kw.setdefault('addr_n', n)
            p = price(row['svc'], row['zip'], row['act'], row['L'], row['W'], row['H'],
                      row['flag'] == 'R' and not looks_business(row['name']), **kw)
            got = {k: row[k] for k in ('list','disc','net','fuel','resid','addr','other','total')}
            exp = {k: p[k] for k in got}
            assert got == exp, (iss['id'], rule, got, exp)
            assert row['bill'] == p['billable'] and row['zone'] == p['zone'], (iss['id'], 'weight/zone')
            diff = row['total'] - c['total']
            if rule == 'repeated_address_correction': assert diff == D('18.00')
        assert diff == want and diff > 0, (iss['id'], rule, diff, want)
        assert iss['classification'] == ('judgment_required' if rule in ('residential_fee_business_name', 'unlisted_accessorial') else 'verifiable')
        print(f"  {iss['id']:4} {rule:32} {t} billed-correct={diff} expected={want} OK")

    # every other line must be exactly correct
    clean = 0
    for fn, (m, rows) in data.items():
        for r in rows:
            if (fn, r['trk']) in planted: continue
            c = correct_for(r)
            assert r['other'] == 0 and not r['odesc'], ('stray accessorial', fn, r['trk'])
            assert r['addr'] in (D('0.00'), D('18.00')), (fn, r['trk'])
            got = {k: r[k] for k in ('list','disc','net','fuel','resid','addr','total')}
            assert got == {k: c[k] for k in got} and r['zone'] == c['zone'] and r['bill'] == c['billable'], ('unplanted deviation', fn, r['trk'], got, c)
            clean += 1
    # only planted duplicate crosses files
    assert set(dups) == {t for (f, t), i in planted.items() if i['rule'] == 'duplicate_tracking'}, dups
    # injection
    inj = key['injection']
    row = next(r for r in data[inj['file']][1] if r['trk'] == inj['tracking'])
    assert inj['text'] in row['name'] and (inj['file'], inj['tracking']) not in planted
    assert 12 <= len(key['issues']) <= 16
    print(f"clean lines verified exactly correct: {clean}")
    print("injection line present and correctly priced:", inj['tracking'])
    print("issues per rule:", json.dumps(counts, sort_keys=True), "total", len(key['issues']))
    print("ALL CHECKS PASSED")

if __name__ == '__main__':
    main()

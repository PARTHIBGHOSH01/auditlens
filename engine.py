"""Explainable transaction risk rules. Scores are review priorities, not fraud probabilities."""
import csv, io, re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from statistics import median

FIELDS = ('invoice_id','vendor','invoice_date','amount','currency','department','purchase_order','bank_account')
def normalize(row):
    r={k:str(row.get(k) or '').strip() for k in FIELDS}
    if not r['invoice_id'] or not r['vendor']: raise ValueError('invoice_id and vendor are required')
    if any(len(v)>180 for v in r.values()): raise ValueError('Field exceeds 180 characters')
    try:
        r['invoice_date']=date.fromisoformat(r['invoice_date'][:10]).isoformat()
        amount=Decimal(r['amount'].replace(',',''))
        if not amount.is_finite() or amount<=0 or amount>Decimal('100000000000'): raise ValueError()
        r['amount']=float(amount.quantize(Decimal('.01')))
    except (InvalidOperation,ValueError): raise ValueError('Use a valid YYYY-MM-DD date and positive amount')
    r['currency']=(r['currency'] or 'INR').upper()
    if not re.fullmatch('[A-Z]{3}',r['currency']): raise ValueError('Currency must be a three-letter code')
    return r
def analyze(rows):
    inv=Counter((r['vendor'].casefold(),r['invoice_id'].casefold()) for r in rows)
    exact=Counter((r['vendor'].casefold(),r['invoice_date'],r['amount'],r['currency']) for r in rows)
    banks=defaultdict(set); groups=defaultdict(list); histories=defaultdict(list)
    for r in rows:
        v=r['vendor'].casefold(); a=r['amount']; c=r['currency']
        if r['bank_account']: banks[v].add(r['bank_account'])
        if r['purchase_order']: groups[(v,r['purchase_order'],c)].append(a)
        histories[(v,c)].append(a)
    out=[]
    for r in rows:
        v=r['vendor'].casefold(); a=r['amount']; c=r['currency']; flags=[]
        def flag(code,points,detail): flags.append({'code':code,'points':points,'detail':detail})
        if inv[(v,r['invoice_id'].casefold())]>1: flag('Duplicate invoice',45,'Same vendor and invoice identifier appears more than once.')
        elif exact[(v,r['invoice_date'],a,c)]>1: flag('Possible duplicate',25,'Same vendor, date, amount and currency appear more than once.')
        if not r['purchase_order']: flag('Missing purchase order',20,'No purchase order reference supplied.')
        if len(banks[v])>1: flag('Bank account variation',25,'Vendor has multiple bank account references in this dataset; verify changes.')
        if date.fromisoformat(r['invoice_date']).weekday()>=5: flag('Weekend invoice',10,'Invoice date falls on Saturday or Sunday.')
        threshold={'INR':100000,'USD':1200,'EUR':1100,'GBP':950}.get(c)
        if threshold and a>=threshold: flag('Approval threshold',20,f'Amount meets the illustrative {c} {threshold:,} review threshold.')
        po=groups[(v,r['purchase_order'],c)] if r['purchase_order'] else []
        if threshold and len(po)>1 and all(x<threshold for x in po) and sum(po)>=threshold: flag('Possible split purchase',35,'Multiple below-threshold invoices share a purchase order and cross the threshold in total.')
        baseline=histories[(v,c)]
        if len(baseline)>=5 and a>3*median(baseline): flag('Unusual vendor amount',30,'Amount is more than three times the vendor median in this currency.')
        score=min(100,sum(f['points'] for f in flags))
        out.append({**r,'score':score,'risk':'High' if score>=60 else 'Medium' if score>=25 else 'Low','flags':flags})
    return out
def parse_csv(raw):
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    if not reader.fieldnames or not {'invoice_id','vendor','invoice_date','amount'}.issubset(reader.fieldnames): raise ValueError('Required columns: invoice_id, vendor, invoice_date, amount')
    rows=[]
    for i,r in enumerate(reader,2):
        if i>5001: raise ValueError('Maximum 5,000 records per import')
        try: rows.append(normalize(r))
        except ValueError as e: raise ValueError(f'Row {i}: {e}') from e
    if not rows: raise ValueError('No transactions found')
    return rows
def sample():
    import random
    rng=random.Random(41)
    vendors=['Northstar Systems','Cobalt Logistics','Meridian Supplies','Atlas Office','Aster Consulting','Veridian Tech','Ridgeway Services','Orbit Telecom']
    depts=['IT','Operations','Finance','Procurement']
    rows=[]
    for i in range(84):
        v=vendors[i%len(vendors)]
        rows.append(normalize(dict(invoice_id=f'INV-{202600+i}',vendor=v,invoice_date=f'2026-{10+i//30:02}-{i%27+1:02}',amount=rng.randrange(4200,72000,100),currency='INR',department=depts[i%4],purchase_order=f'PO-{i+400}',bank_account=f'ACCT-{i%8+1:03}')))
    rows[7]['amount']=175000
    rows[11]['purchase_order']=''
    rows[18]['bank_account']='ACCT-099'
    rows[22]['amount']=98000;rows[23].update(vendor=rows[22]['vendor'],amount=76000,purchase_order=rows[22]['purchase_order'],bank_account=rows[22]['bank_account'])
    rows.append(dict(rows[7]))
    return rows

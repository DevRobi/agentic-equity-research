"""Deterministic arithmetic with explicit currency, unit, period and issuer checks."""
import math

def comparable(a,b):
 for key in ('company','period','currency','unit'):
  if not a.get(key) or a[key]!=b.get(key):raise ValueError('Incompatible or missing '+key)
 for fact in (a,b):
  if type(fact.get('value')) not in (int,float) or not math.isfinite(fact['value']):raise ValueError('Invalid financial value')

def fcf(operating_cash_flow,cash_capex):
 comparable(operating_cash_flow,cash_capex)
 if cash_capex['value']<0:raise ValueError('Cash capex must be a positive outflow, explicitly normalized')
 return dict(value=operating_cash_flow['value']-cash_capex['value'],unit=operating_cash_flow['unit'],currency=operating_cash_flow['currency'],period=operating_cash_flow['period'],company=operating_cash_flow['company'],formula='operating_cash_flow - cash_capex',citations=operating_cash_flow['citations']+cash_capex['citations'])

def baseline(facts):
 result=[]
 for a in facts:
  if a.get('metric')!='operating_cash_flow':continue
  for b in facts:
   if b.get('metric')!='cash_capex_positive':continue
   try:result.append(fcf(a,b))
   except ValueError:continue
 return result

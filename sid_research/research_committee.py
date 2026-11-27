"""Independent analyst roles, followed by one evidence-led model reconciliation."""
import json
import re
from pathlib import Path
from . import agentic_profile

ROLES={
 'opportunity':'''Identify the strongest evidence-backed improvement or cheap-with-realization
case. Test why this issuer captures value before earnings make it obvious, what the
price assumes, and whether management/capital allocation can realize value. Challenge
unnecessarily pessimistic assumptions as well as heroic ones; do not force a buy.
Check whether a ten-period transition models future mature cash generation rather
than freezing current losses or terminating before the improvement can occur.
If every value is zero, test population/unit definitions, adoption, operating
leverage and horizon before accepting economic failure as the explanation.''',
 'downside':'''Act as an independent downside and financing analyst. Test the no-improvement
counterfactual, liquidity, maturities, dilution, cash burn, governance, value traps and
permanent impairment. Do not assume that a lifesaving product guarantees uptake or
that a low multiple protects principal. Do not invent risks to sound skeptical.''',
 'valuation':'''Act as an independent accounting and valuation analyst. Reconcile periods,
units, probability weighting, net claims, terminal dependence, dividends versus retained
cash, future exit multiples and dilution. Test whether qualitative evidence supports
the model's range. A projection is not a reported fact. Treat code arithmetic as
authoritative; identify economic/input problems precisely rather than rewriting math.
Check the method: every demand stream the sources name is modelled separately or
excluded for a stated reason (demand_inventory); each risk is counted once (risk_placement;
name any risk cut through probability AND share AND price AND the discount rate as a
double count); cogs_ratio matches the contribution margin measured over several periods
(measured_operating_leverage, segment disclosures), not one trough quarter; and the DCF,
exit-multiple and replacement-cost values reconcile (compare dcf_implied_multiple with the
named peer and transaction multiples). Flag errors in either direction.''',
}
REVIEW='''Review the supplied proposal independently from the other analyst roles.
Use only the supplied source notes, retrieved passages, diligence and calculated
facts. You have not seen another analyst's conclusions. Return JSON
{role:string,verdict:retain|revise,arguments:[{statement:string,note_ids:[string]}],
feedback:[string],unresolved:[string]}. Factual arguments need valid supplied note
IDs. Use source_aliases (E1, E2, ...) when provided; they resolve to canonical
source-note IDs. An assumption or unresolved uncertainty may have no IDs only if explicitly
labeled as such. Feedback must identify a concrete proposed correction or test,
not generic warnings. Disagreement is allowed. Do not use teaching examples as facts.
'''


DOUBLE=re.compile(r'double[- ]?count|double[- ]?penal|counted (?:twice|more than once)|stack(?:ed|ing)? (?:haircut|discount|penalt)|'
                  r'compound(?:ed|ing)? (?:haircut|discount)|same risk',re.I)


def one_edit(a,b):
    if not a or not b or a[0]!=b[0] or abs(len(a)-len(b))>1:return False
    if len(a)==len(b):return sum(x!=y for x,y in zip(a,b))<=1
    short,long=(a,b) if len(a)<len(b) else (b,a)
    i=0
    while i<len(short) and short[i]==long[i]:i+=1
    return short[i:]==long[i+1:]


def validate_review(value,role,ids,aliases=None):
    if not isinstance(value,dict) or value.get('verdict') not in ('retain','revise'):raise ValueError('Analyst must retain or revise')
    if not isinstance(value.get('arguments'),list):raise ValueError('Analyst needs attributed arguments')
    if any(not isinstance(value.get(key),list) or any(not isinstance(x,str) for x in value[key]) for key in ('feedback','unresolved')):
        raise ValueError('Analyst feedback and unresolved issues must be strings')
    retained=[];withheld=0
    for argument in value['arguments']:
        if not argument.get('statement') or not isinstance(argument.get('note_ids'),list):raise ValueError('Analyst argument needs text and note IDs')
        repaired={};references=[];invalid=False
        for reference in argument['note_ids']:
            canonical=(aliases or {}).get(reference,reference)
            if canonical not in ids:
                matches=[ref for ref in ids if isinstance(canonical,str) and one_edit(canonical,ref)]
                if len(matches)!=1:invalid=True;break
                repaired[reference]=matches[0];canonical=matches[0]
            references.append(canonical)
        if invalid:
            withheld+=1;continue
        argument['note_ids']=list(dict.fromkeys(references))
        if repaired:argument['repaired_note_ids']=repaired
        if not references and not any(word in argument['statement'].lower() for word in ('assum','unknown','uncertain','not established','calculated','model','proposal','arithmetic')):
            withheld+=1;continue
        retained.append(argument)
    value['arguments']=retained
    if withheld:
        value['withheld_argument_count']=withheld
        value['unresolved'].append(f'{withheld} analyst argument(s) withheld for unverifiable evidence references. Raw responses remain in the audit.')
        # Feedback remains proposed tests, not new source evidence.
        value['feedback']=['Verify this reviewer hypothesis against the supplied originals/calculations: '+f for f in value['feedback']] if retained else []
        if not retained:value['verdict']='retain'
    value['role']=role
    return value


def review(db,ticker,stage,packet,proposal,ids,progress=lambda message:None):
    from . import document_research as research
    results=[]
    aliases={'E'+str(i+1):ref for i,ref in enumerate(sorted(ids))}
    # Each role sees the same proposal/evidence, never earlier role responses, so the
    # roles are independent and run in parallel (llm.complete caps calls in flight).
    from .research_memory import compact_packet
    brief=compact_packet(packet)  # reviewers get the research brief, not the whole corpus
    def one(conn,role,mandate):
        request=dict(**brief,proposal=proposal,analyst_role=role,source_aliases=aliases)
        return research.cached_output(conn,ticker,'committee_'+stage+'_'+role,request,
            REVIEW+'\n'+mandate+'\n'+agentic_profile.STRATEGY,
            lambda v,r=role:validate_review(v,r,ids,aliases),4500)
    path=research.database_path(db) if db is not None else None
    if path and len(ROLES)>1:
        import sqlite3
        from concurrent.futures import ThreadPoolExecutor
        progress('Independent '+', '.join(ROLES)+' analyst challenges (in parallel)')
        def worker(item):
            conn=sqlite3.connect(path,timeout=60);conn.row_factory=sqlite3.Row
            try:return one(conn,*item)
            finally:conn.close()
        with ThreadPoolExecutor(max_workers=len(ROLES)) as pool:
            results=list(pool.map(worker,ROLES.items()))
    else:
        for role,mandate in ROLES.items():
            progress('Independent '+role+' analyst challenge')
            results.append(one(db,role,mandate))
    return dict(roles=results,feedback=list(dict.fromkeys(f for v in results for f in v['feedback'])),
                unresolved=list(dict.fromkeys(f for v in results for f in v['unresolved'])),
                method='Three independent role contexts using the configured model; not independent model providers or calibrated investment probabilities.')


def reconcile_model(db,root,ticker,packet,spec,validator,ids,progress=lambda message:None):
    from . import document_research as research
    from .research_memory import compact_packet
    committee=review(db,ticker,'model',packet,spec,ids,progress)
    revised=spec
    if any(v['verdict']=='revise' for v in committee['roles']):
        progress('Reconciling analyst challenges and recalculating the model')
        prompt=agentic_profile.ASSUMPTIONS+'''
Reconcile the supplied independent analyst reviews against proposed_specification.
Preserve supported assumptions when a reviewer is wrong. Change only what evidence or
economic consistency warrants.
Return a JSON PATCH, not the whole specification: include ONLY the fields you change,
nested at their normal paths (e.g. {"cases":{"Base":{"discount_rate":0.11}}}). Omitted
fields keep their values from proposed_specification. A supplied array replaces the whole
array; to change one item of an array (e.g. one driver or assumption), use an object keyed
by its zero-based index ({"assumptions":{"3":{...}}}). Always include reconciliation:
[{issue:string,resolution:string,status:changed|retained|unresolved}] covering every
material reviewer challenge, including the ones you retain. Preserve material
unresolved disagreements. No desired target price or positive outcome is required.
Use economic_diagnostics: compare peak revenue with operating break-even and test
population definitions, pricing and the cost structure using the supplied mechanical
sensitivities. A blanket uncertainty disclaimer does not resolve an economic challenge.
For each material reviewer challenge, explain an actual numerical correction or a
specific evidence/economic reason for retaining the input; retain unproved issues
as unresolved. Sensitivity outputs are not facts, selected forecasts or target values.
Never choose assumptions to reproduce a user-suggested valuation.
A reviewer challenge that a risk is counted twice (stacked haircuts) may not be left
unresolved: remove the duplicate haircut (status changed) or show from evidence that the
places capture different risks (status retained), and update risk_placement to match.'''
        # Keys a model may add around a patch that are not part of the specification.
        NOTE_KEYS={'reconciliation','patch_note','status','reason','error','note','notes'}

        def checked(value):
            # The reply is a patch: merge it into the proposed model, then validate the whole.
            value=value if isinstance(value,dict) else {}
            given=value.get('reconciliation') if isinstance(value.get('reconciliation'),list) else []
            items=[i for i in given if isinstance(i,dict) and i.get('status') in ('changed','retained','unresolved')
                   and i.get('issue') and i.get('resolution')]
            merged=research.preserve_missing_fields(spec,{k:v for k,v in value.items() if k not in NOTE_KEYS})
            result=validator(merged)
            # Reconciliation improves the model but must never end the run. Any reviewer
            # challenge the reply did not account for is recorded as unresolved, visibly.
            covered=' '.join(i['issue'] for i in items).lower()
            for feedback in committee.get('feedback') or []:
                if feedback[:60].lower() not in covered:
                    items.append(dict(issue=feedback,status='unresolved',
                        resolution='No model-level response was recorded for this challenge; the proposed input was kept.'))
            if not items:
                items=[dict(issue='Analyst review',status='retained',resolution='Reviewers requested revision without specific feedback; the proposed model was kept.')]
            result['reconciliation']=items
            if value.get('status')=='no_patch' or not any(k not in NOTE_KEYS for k in value):
                result['reconciliation_note']='The reconciliation step proposed no changes; every reviewer challenge above is recorded as unresolved.'
            return result
        def strict(value):
            # A double-counted risk flagged by a reviewer must be resolved, not carried as "unresolved".
            result=checked(value)
            flagged=[f for f in committee.get('feedback') or [] if DOUBLE.search(f)]
            answered=[i for i in result['reconciliation'] if DOUBLE.search(i['issue']+' '+i['resolution']) and i['status']!='unresolved']
            if flagged and not answered:
                raise ValueError('Reviewers flagged a risk counted more than once: '+' | '.join(f[:200] for f in flagged[:3])+
                    '. Resolve it: remove the duplicate haircut (status changed) or retain with specific evidence that the '
                    'places capture different risks (status retained). Update risk_placement accordingly.')
            return result
        request=dict(**compact_packet(packet),proposed_specification=spec,committee=committee)
        try:
            revised=research.cached_output(db,ticker,'committee_model_reconciliation',request,prompt,strict,12000)
        except ValueError:
            # Reconciliation must never end the run; keep the challenge visible as unresolved instead.
            progress('Double-counted risk not resolved after retries; recording it as unresolved')
            revised=research.cached_output(db,ticker,'committee_model_reconciliation_lenient',request,prompt,checked,12000)
    path=Path(root)/'research_notes';path.mkdir(parents=True,exist_ok=True)
    (path/(ticker.replace('.','_')+'_model_debate.json')).write_text(json.dumps(dict(committee=committee,reconciliation=revised.get('reconciliation',[])),indent=2))
    return revised,committee

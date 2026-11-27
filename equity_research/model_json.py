"""Conservative JSON punctuation recovery. Never rewrite strings or scalar values."""
import json
import re


def container_stack(text,end):
    stack=[];quoted=False;escaped=False
    for char in text[:end]:
        if quoted:
            if escaped:escaped=False
            elif char=='\\':escaped=True
            elif char=='"':quoted=False
        elif char=='"':quoted=True
        elif char in '[{':stack.append(char)
        elif char in ']}':
            if not stack or stack[-1]!=('[' if char==']' else '{'):return None
            stack.pop()
    return stack if not quoted else None


def parse(text):
    """Only delimiter edits supported by parser state; incomplete output still fails."""
    original=text;edits=[]
    if text.strip().startswith('```'):
        match=re.fullmatch(r'\s*```(?:json)?\s*\n([\s\S]*?)\n```\s*',text)
        if match:text=match[1];edits.append('removed JSON code fence')
    for _ in range(9):
        try:return json.loads(text,strict=False),edits
        except json.JSONDecodeError as exc:
            if exc.msg=='Extra data':
                # A complete JSON value followed by more output (a note, a duplicate, a second
                # object): keep the first complete value; the caller's validator checks it.
                start=len(text)-len(text.lstrip())
                value,end=json.JSONDecoder(strict=False).raw_decode(text,start)
                return value,edits+[f'ignored {len(text)-end} trailing characters after a complete JSON value']
            pos=exc.pos;stack=container_stack(text,pos)
            if len(edits)>=8 or stack is None or not stack or pos>=len(text):
                exc.model_content=original;raise
            char=text[pos];changed=False
            if exc.msg.startswith('Illegal trailing comma') and char==',':
                expected=']' if stack[-1]=='[' else '}'
                if text[pos+1:].lstrip().startswith(expected):
                    text=text[:pos]+text[pos+1:];edits.append(f'removed trailing comma at {pos}');changed=True
            elif exc.msg=="Expecting ',' delimiter":
                # E.g. a gaps array ending with an extra } before its proper ].
                if char in ']}' and stack[-1]!=('[' if char==']' else '{'):
                    expected=']' if stack[-1]=='[' else '}'
                    if text[pos+1:].lstrip().startswith(expected):
                        text=text[:pos]+text[pos+1:];edits.append(f'removed mismatched delimiter at {pos}');changed=True
                # Two otherwise valid members/elements lacking a comma.
                elif char in '"{[-0123456789' or text[pos:].startswith(('true','false','null')):
                    text=text[:pos]+','+text[pos:];edits.append(f'inserted missing comma at {pos}');changed=True
            elif exc.msg in ('Expecting value','Expecting property name enclosed in double quotes') and char in ']}':
                before=text[:pos].rstrip()
                if before.endswith(',') and stack[-1]==('[' if char==']' else '{'):
                    comma=len(before)-1;text=text[:comma]+text[comma+1:];edits.append(f'removed trailing comma at {comma}');changed=True
            if not changed:
                exc.model_content=original;raise
    raise ValueError('JSON recovery edit limit reached')

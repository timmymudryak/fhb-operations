"""Offline strict validator for the seven deidentified benchmark examples."""
import json, re, hashlib, datetime as dt
from pathlib import Path

BASE=Path(__file__).resolve().parent
def unique(pairs):
 out={}
 for k,v in pairs:
  if k in out:raise ValueError('repeated_key')
  out[k]=v
 return out

def deny_constant(raw):
 raise ValueError('non_json_number')

def score(text,expected):
 if not isinstance(text,str) or len(text.encode('utf-8'))>4096:return False,'size_or_type'
 try:
  answer=json.loads(text,object_pairs_hook=unique,parse_constant=deny_constant)
 except (ValueError,RecursionError):return False,'invalid_or_duplicate_json'
 if type(answer) is not dict or set(answer)!=set(expected):return False,'wrong_keys'
 if any(type(answer[k]) is not type(v) for k,v in expected.items()):return False,'wrong_type'
 if any(answer[k]!=v for k,v in expected.items()):return False,'wrong_value'
 return True,'exact'


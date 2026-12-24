"""Product prefix is the authoritative customer classification."""
MAPPING={'A':'TEL','B':'SEMES','C':'AMAT','D':'SEC','E':'LAM','Z':'Others','F':'이와타니','G':'Ronda Korea'}
UNKNOWN='미등록'
def customer(code):return MAPPING.get(str(code or '').strip()[:1].upper(),UNKNOWN)
def sql(column='f.code'):
    return 'CASE SUBSTR(UPPER(TRIM('+column+')),1,1) '+''.join("WHEN '"+k+"' THEN '"+v+"' " for k,v in MAPPING.items())+"ELSE '미등록' END"
def sync(db,folder):
    # Compatibility hook: no source-column parsing or customer override is used.
    pass

# %%
BLOCK_TABLE_PATTERN = r"\\begin\{tabular\}(?:\{[^{}]*\})?(.*?)\\end\{tabular\}"
STATE_PATTERN = r"\\\((.*?)\\\)|\$(.*?)\$"
LATEX_LABEL_PATTERN = r"\\[a-zA-Z]+(?:\\[a-zA-Z]+)*\_*\s*"
MATH_LABELS = ["\\Sigma"]
import re

from typing_extensions import Dict

def _extract_text(string: str):
    labels_latex = re.findall(LATEX_LABEL_PATTERN,string)
    for label in labels_latex:
        string = string.replace(label,"")
    string = string.replace('{','')
    string = string.replace('}','')
    string = string.replace('$','')
    array_txt = string.split('&')
    return [txt.strip() for txt in array_txt]
# %%
def latex_table_to_afd(table: str) -> tuple[list,set,str|None,list[str],dict]:
    """
    Args:
        table (str): Tabla en codigo LaTex crudo
    Returns:
        set: Conjunto de estados finitos
        set: Conjunto de estados finales
        str: Estados finales
        dict[tuple,str]: Funcion de trancision
    """
    Q = []
    F = set()
    q0 = None
    delta = {}

    rm_metadata = table[
        table.find("\\begin{tabular}")+len("\\begin{tabular}"):
        table.find("\\end{tabular}")
    ]

    rows = []
    aux = 0
    while True:
        end_row = rm_metadata.find(" \\\\ ",aux)
        if end_row < 0:
            break
        rows.append(rm_metadata[aux:end_row])
        aux = end_row + 3
    header = _extract_text(rows[0])[1:]
    rows = [row_str.split("&") for row_str in rows]

    for i in range(1,len(rows)):
        state = rows[i][0]
        state_match = re.findall(STATE_PATTERN,state)
        state = state_match[0]
        state = state[0] if state[0] else state[1]
        label_initial_state = re.findall(LATEX_LABEL_PATTERN,state)
        for label in label_initial_state:
            state = state.replace(label," ").strip()
            if "\\rightarrow" in label:
                q0 = state

        if state.find("^*") + 1 :
            F.add(state.strip())

        Q.append(state.strip())
    assert len(Q) == len(set(Q)), "Estados duplicados en Q."

    for i,state in enumerate(Q):
        for h,symbol in enumerate(header):
            next = rows[1+i][1+h]
            next = next.replace("\\(","")
            next = next.replace("\\)","")
            next = next.replace("$","").strip()
            if next in ['-']:
                continue
            assert next in Q, f"El estado {next} transicionado no se encuentra en Q"

            delta[(state,symbol)] = next
    return Q, F, q0,header, delta

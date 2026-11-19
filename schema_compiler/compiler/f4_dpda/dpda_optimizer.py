from typing import Any, Optional

from compiler.f4_dpda.dpda_model import StackOp, Transition, WeightedDPDA


def verify_determinism(dpda: WeightedDPDA) -> list[str]:
    errors: list[str] = []
    seen: dict[tuple[int, str, Optional[str]], Transition] = {}
    for t in dpda.transitions:
        key = (t.src, t.token, t.key_match)
        if key in seen:
            prev = seen[key]
            errors.append(
                f"No determinismo en estado {t.src} con token={t.token}, key={t.key_match}: "
                f"dst {prev.dst} vs {t.dst}"
            )
        else:
            seen[key] = t
    return errors


def _make_hashable(val: Any) -> Any:
    if isinstance(val, dict):
        return tuple(sorted((k, _make_hashable(v)) for k, v in val.items()))
    if isinstance(val, (list, tuple)):
        return tuple(_make_hashable(v) for v in val)
    return val


def _extract_ret_state(stack_arg: Any) -> Optional[int]:
    if isinstance(stack_arg, int):
        return stack_arg
    if isinstance(stack_arg, dict) and isinstance(stack_arg.get("return_state"), int):
        return stack_arg["return_state"]
    return None


def _remap_stack_arg(stack_arg: Any, partition: dict[int, int]) -> Any:
    if isinstance(stack_arg, int):
        return partition[stack_arg]
    if isinstance(stack_arg, dict) and isinstance(stack_arg.get("return_state"), int):
        updated = dict(stack_arg)
        updated["return_state"] = partition[stack_arg["return_state"]]
        return updated
    return stack_arg


def minimize_dpda(dpda: WeightedDPDA) -> WeightedDPDA:
    all_states = list(dpda.states.keys())
    partition: dict[int, int] = {
        s: (1 if s == dpda.accept_state else 0) for s in all_states
    }

    trans_by_src: dict[int, list[Transition]] = {s: [] for s in all_states}
    for t in dpda.transitions:
        trans_by_src[t.src].append(t)

    changed = True
    while changed:
        changed = False
        signatures: dict[tuple, int] = {}
        new_partition: dict[int, int] = {}
        next_group = 0

        for s in all_states:
            sig_items = []
            for t in sorted(trans_by_src[s], key=lambda x: (x.token, x.key_match or "")):
                dst_group = -1 if t.dst == -1 else partition[t.dst]
                if t.stack_op in (StackOp.PUSH, StackOp.INC_AND_PUSH):
                    ret_sid = _extract_ret_state(t.stack_arg)
                    arg_group = (
                        partition[ret_sid]
                        if ret_sid is not None
                        else _make_hashable(t.stack_arg)
                    )
                else:
                    arg_group = _make_hashable(t.stack_arg)

                preds_sig = tuple(
                    (
                        p.kind,
                        _make_hashable(p.operand),
                        p.cost,
                        p.comb_id,
                        p.branch_idx,
                        p.parent_comb_id,
                        p.parent_branch_idx,
                        p.violation_weight,
                    )
                    for p in t.predicates
                )
                sig_items.append((
                    t.token,
                    t.key_match,
                    t.consume,
                    preds_sig,
                    dst_group,
                    t.stack_op,
                    arg_group,
                    t.base_weight,
                    _make_hashable(t.kill_by_comb),
                ))
            sig = (partition[s], tuple(sig_items))
            if sig not in signatures:
                signatures[sig] = next_group
                next_group += 1
            new_partition[s] = signatures[sig]

        if len(set(new_partition.values())) != len(set(partition.values())):
            changed = True
            partition = new_partition

    new_states: dict[int, str] = {}
    for s in sorted(all_states):
        g = partition[s]
        if g not in new_states:
            new_states[g] = dpda.states[s]

    new_transitions: list[Transition] = []
    seen_edges = set()
    for t in dpda.transitions:
        src_g = partition[t.src]
        dst_g = -1 if t.dst == -1 else partition[t.dst]
        arg_g = (
            _remap_stack_arg(t.stack_arg, partition)
            if t.stack_op in (StackOp.PUSH, StackOp.INC_AND_PUSH)
            else t.stack_arg
        )
        edge_key = (
            src_g,
            t.token,
            t.key_match,
            dst_g,
            t.stack_op,
            _make_hashable(arg_g),
            _make_hashable(t.kill_by_comb),
        )
        if edge_key not in seen_edges:
            seen_edges.add(edge_key)
            new_transitions.append(
                Transition(
                    src=src_g,
                    token=t.token,
                    key_match=t.key_match,
                    consume=t.consume,
                    predicates=t.predicates,
                    dst=dst_g,
                    stack_op=t.stack_op,
                    stack_arg=arg_g,
                    base_weight=t.base_weight,
                    kill_by_comb=dict(t.kill_by_comb),
                )
            )

    new_ptr_map = {ptr: partition[sid] for ptr, sid in dpda.pointer_to_entry.items()}
    return WeightedDPDA(
        states=new_states,
        initial_state=partition[dpda.initial_state],
        accept_state=partition[dpda.accept_state],
        transitions=new_transitions,
        pointer_to_entry=new_ptr_map,
        compiled_dfas=dpda.compiled_dfas,
    )

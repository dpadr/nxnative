"""Mesh outputs written straight to Metal's mesh (direct) instead of staged in the emulated stage memory: a pass over a mesh shader's MSL as dmsh_meshstage.to_stage writes it.

The guest writes vertex v's attribute word c at byte (v >> 5) * block + (v % 32) * 4 + out + c * 128 of the stage memory (AST, InstEmitAmpereMem.cs AStageOut), and the wrapper copied every
vertex out after the body. With 32 threads (one simdgroup) the guest's vertex numbers are v = min(lane + 32j, last) (Ocarina of Time's foliage meshes: lane = the subgroup invocation, last =
the meshlet's vertex count - 1): thread `lane` owns the vertices lane + 32j, as the copy-out loop hands them over. Here each such store goes to the thread's own vertex j (a dm_vertex_t in
registers), kept only where v = lane + 32j: where the clamp gives last instead, the store writes the vertex its owner lane writes, a race in the staging whose outcome may be the owner's
value. After the body each thread hands its vertices to the mesh with set_vertex. The vertex blocks leave the stage memory, which keeps the workgroup number, the payload, per-primitive blocks,
the primitive count and index bytes, plus one zero word that stands for the vertex blocks to a read that precedes every vertex store.

The pass leaves the shader staged (returns the reason) where it cannot show the same outputs:
  - a store into the vertex blocks whose address is not of that form, or whose vertex number is not lane + 32j or min(lane + 32j, x) with lane the subgroup invocation (a guest function's
    out-parameter, a loop's phi);
  - a dynamic store or byte store not shown to lie outside the vertex blocks (byte = x + k with k past them, x an offset the guest adds);
  - a read of the vertex blocks: a constant index in them, or a dynamic index after the first vertex store in program order, or in a loop;
  - a workgroup of other than 32 threads.
The fill before the body becomes one loop and one barrier: the payload, the workgroup number and zero for every other word (it was a zero loop, the payload, the number, three barriers).
"""
import re

_DEF = re.compile(r'^\s*(?:const\s+)?(int|uint|float)\s+(_\d+)\s*=\s*(.+);$', re.M)


def _balanced(s):
    d = 0
    for ch in s:
        d += ch == '('; d -= ch == ')'
        if d < 0: return False
    return d == 0


def _strip(e):
    e = e.strip()
    while True:
        m = re.fullmatch(r'(?:int|uint|as_type<(?:int|uint|float)>)\((.*)\)', e)
        if m and _balanced(m[1]): e = m[1].strip(); continue
        m = re.fullmatch(r'\((.*)\)', e)
        if m and _balanced(m[1]): e = m[1].strip(); continue
        return e


class Body:
    def __init__(self, text, lanes):
        self.text, self.lanes = text, lanes
        self.defs, self.types = {}, {}
        for m in _DEF.finditer(text):
            self.defs.setdefault(m[2], []).append(m[3]); self.types[m[2]] = m[1]

    def single(self, v):
        """v is assigned once, at its declaration."""
        return len(self.defs.get(v, [])) == 1 and len(re.findall(r'(?<![\w.])' + v + r'\s*=(?!=)', self.text)) == 1

    def val(self, e):
        """e with bit-preserving casts dropped and a variable replaced by its single definition, until neither applies (int() / uint() of a float is a numeric conversion: kept)."""
        for _ in range(8):
            m = re.fullmatch(r'(?:int|uint)\((_\d+)\)', e.strip())
            if m and self.types.get(m[1]) == 'float': return e.strip()
            e = _strip(e)
            if re.fullmatch(r'_\d+', e) and self.single(e): e = self.defs[e][0]; continue
            return e
        return e

    def is_lane(self, e):
        e = self.val(e)
        return e in self.lanes

    def lane_plus(self, e):
        """e = lane + c (c a multiple of 32, or 0): c, else None."""
        e = self.val(e)
        if self.is_lane(e): return 0
        m = re.fullmatch(r'(\S+)\s*\+\s*(\d+)', e) or re.fullmatch(r'(\d+)\s*\+\s*(\S+)', e)
        if not m: return None
        a, c = (m[1], m[2]) if m[2].isdigit() else (m[2], m[1])
        return int(c) if self.is_lane(a) and int(c) % 32 == 0 else None

    def vertex_number(self, v):
        """v's slot (j, the guard expression or None): v = lane + 32j, or v = min(lane + 32j, x) guarded by v == lane + 32j."""
        if not self.single(v): return None
        e = _strip(self.defs[v][0])
        c = self.lane_plus(e)
        if c is not None: return c // 32, None
        m = re.fullmatch(r'min\((.*)\)', e)
        if m:
            args = _split(m[1])
            if len(args) == 2:
                for a in args:
                    c = self.lane_plus(a)
                    if c is not None: return c // 32, f'{v} == uint({a})'
        return None

    def word(self, idx):
        """A word index's form: ('const', n), ('vertex', V, K, BB) with byte = (V >> 5) * BB + (V % 32) * 4 + K, ('off', K) with byte = x + K, or ('dyn',)."""
        e = _strip(idx)
        if re.fullmatch(r'\d+u?', e): return ('const', int(e.rstrip('u')))
        e = self.val(e)
        m = re.fullmatch(r'(.+?)\s*>>\s*(?:uint\()?2\)?', e)
        if not m: return ('dyn',)
        return self.byte(m[1])

    def byte(self, e):
        e = self.val(e)
        if re.fullmatch(r'\d+', e): return ('constb', int(e))
        m = re.fullmatch(r'(\S+)\s*\+\s*(-?\d+)', e)
        if not m: return ('dyn',)
        base, k = m[1], int(m[2])
        v = self.vertex_base(base)
        return ('vertex', v[0], k, v[1]) if v else ('off', k)

    def vertex_base(self, base):
        e = self.val(base)
        m = re.fullmatch(r'(\S+)\s*\+\s*(\S+)', e)
        if not m: return None
        for a, b in ((m[1], m[2]), (m[2], m[1])):
            ea, eb = self.val(a), self.val(b)
            ma = re.fullmatch(r'(\S+)\s*\*\s*(\d+)', ea) or re.fullmatch(r'(\S+)\s*<<\s*(\d+)', ea)
            mb = re.fullmatch(r'124\s*&\s*(\S+)', eb) or re.fullmatch(r'(\S+)\s*&\s*124', eb)
            if not (ma and mb): continue
            mk = re.fullmatch(r'(.+?)\s*>>\s*(?:uint\()?5\)?', self.val(ma[1]))
            sh = self.val(mb[1])
            ms = re.fullmatch(r'(\S+)\s*<<\s*2', sh) or re.fullmatch(r'(\S+)\s*\*\s*4', sh)
            if not (mk and ms): continue
            v1, v2 = self.root(mk[1]), self.root(ms[1])
            if v1 == v2 and re.fullmatch(r'_\d+', v1): return v1, int(ma[2]) if '*' in ea else 1 << int(ma[2])
        return None

    def root(self, e):
        """The variable e names through casts and copies (int _953 = _951;)."""
        e = _strip(e)
        while re.fullmatch(r'_\d+', e) and self.single(e) and re.fullmatch(r'_\d+', _strip(self.defs[e][0])): e = _strip(self.defs[e][0])
        return e


def _split(s):
    out, d, cur = [], 0, ''
    for ch in s:
        if ch == ',' and not d: out.append(cur.strip()); cur = ''; continue
        d += ch in '(['; d -= ch in ')]'; cur += ch
    return out + [cur.strip()]


def _loopy(text, pos):
    """Whether pos lies in a loop body: track loop headers to the brace that opens them."""
    depth, loops, pend = 0, [], False
    for m in re.finditer(r'\b(?:for|while)\s*\(|\bdo\b|\{|\}', text[:pos]):
        t = m[0]
        if t == '{':
            depth += 1
            if pend: loops.append(depth); pend = False
        elif t == '}':
            if loops and loops[-1] == depth: loops.pop()
            depth -= 1
        else:
            pend = True
    return bool(loops)


def transform(msl):
    """(new MSL, facts) or (None, reason)."""
    mm = re.search(r'\[\[mesh\]\] void main0\(.*\n\{\n\s*threadgroup spvUnsafeArray<uint, (\d+)> (_\d+);\n\s*for \(uint i = (\w+); i < \d+u; i \+= (\d+)u\)', msl)
    if not mm: return None, 'no mesh entry'
    words, mem, lid, thr = int(mm[1]), mm[2], mm[3], int(mm[4])
    if thr != 32: return None, f'{thr} threads'
    m = re.search(r'    for \(uint n = \w+; n < (\d+)u; n \+= 32u\)\n    \{\n        uint b = (\d+)u \+ \(n / 32u\) \* (\d+)u \+ n % 32u;\n        dm_vertex_t v;\n((?:        v\.\w+ = .*;\n)+)', msl)
    if not m: return None, 'no vertex copy-out'
    nv, out, stride, sets = int(m[1]), int(m[2]), int(m[3]), m[4]
    comps = {}
    for line in sets.strip('\n').split('\n'):
        f = re.match(r'\s*v\.(\w+) = (.*);', line)
        items = re.findall(r'as_type<float>\(' + mem + r'\[b \+ (\d+)u\]\)|(?<![\w.])(1\.0|0\.0)(?![\w.])', f[2])
        for li, (k, _) in enumerate(items):
            if k: comps[int(k)] = f[1] + ('.' + 'xyzw'[li] if len(items) > 1 else '')
    vblocks = (nv + 31) // 32
    vlen = vblocks * stride
    vlo, vhi = out, out + vlen
    nw = words - vlen + 1
    zw = nw - 1
    bs = msl.find('static inline __attribute__((always_inline)) void dm_stage_body(')
    be = msl.find('\nstruct dm_payload_t')
    if bs < 0 or be < 0: return None, 'no stage body'
    body_text = msl[bs:be]
    lanes = set()
    if 'uint gl_SubgroupInvocationID' in body_text.split('{', 1)[0]: lanes.add('gl_SubgroupInvocationID')
    for var in re.findall(r'(\w+)\s*\[\[thread_position_in_threadgroup\]\]', msl[be:]): lanes.add(var)
    b = Body(body_text, lanes)
    acc = list(re.finditer(re.escape(mem) + r'\[([^\]]*)\](\s*=(?!=))?', body_text))
    first = None
    edits = []   # (start, end, replacement)
    vstores = []   # (match, V, component word)
    for a in acc:
        if not a[2]: continue
        r = b.word(a[1])
        if r[0] == 'vertex':
            v, k, bb = r[1], r[2], r[3]
            if bb != stride * 4: return None, f'vertex store block {bb} bytes, not {stride * 4}'
            c = k - out * 4
            if c < 0 or c >= stride * 4 or c % 128: return None, f'vertex store at +{k}, not a component of a block'
            if c // 4 not in comps: return None, f'vertex store to component word {c // 4}, which the copy-out does not read'
            vstores.append((a, v, c // 4))
            if first is None: first = a.start()
        elif r[0] == 'const':
            if vlo <= r[1] < vhi: return None, f'constant store {r[1]} into the vertex blocks'
            edits.append((a.start(), a.end() - len(a[2]), f'{mem}[{_rm(r[1], vlo, vhi, vlen, zw)}]'))
        elif r[0] == 'off' and r[1] >= vhi * 4:
            edits.append((a.start(), a.end() - len(a[2]), f'{mem}[dm_rm(uint({a[1]}))]'))
        else:
            return None, f'store {mem}[{a[1]}] not shown outside the vertex blocks'
    if not vstores: return None, 'no vertex stores'
    variables = list(dict.fromkeys(v for _, v, _ in vstores))
    numbers = {v: b.vertex_number(v) for v in variables}
    written = {v: {c for _, w, c in vstores if w == v} for v in variables}
    every = set().union(*written.values())
    blocks = {}   # writer mode: variable -> (block start, block end)
    if all(numbers.values()):
        mode = 'slot'
        slots = sorted(range(vblocks))
        for a, v, c in vstores:
            j, guard = numbers[v]
            if j >= vblocks: return None, f'vertex slot {j} past {vblocks} blocks'
            le = body_text.find(';', a.end())
            st = f'dm_vo{j}.{comps[c]} = as_type<float>({body_text[a.end():le].strip()})'
            edits.append((a.start(), le, f'if ({guard}) {st}' if guard else st))
    elif all(written[v] == every for v in variables) and all(b.single(v) for v in variables):
        # each vertex variable writes every component: its thread holds the whole vertex and hands it to the mesh after its last store
        mode = 'writer'
        slots = []
        for i, v in enumerate(variables):
            pos = [a.start() for a, w, _ in vstores if w == v]
            blk = _common_block(body_text, pos)
            if blk is None: return None, f'vertex {v} stores in no common block'
            s0, s1 = blk
            region = body_text[min(pos):s1]
            if re.search(r'\b(?:break|continue)\s*;', region): return None, f'break / continue after vertex {v} stores'
            blocks[v] = blk
        for a, v, c in vstores:
            i = variables.index(v)
            le = body_text.find(';', a.end())
            edits.append((a.start(), le, f'dm_wv{i}.{comps[c]} = as_type<float>({body_text[a.end():le].strip()}); dm_ww{i} = true'))
        for i, v in enumerate(variables):
            s0, s1 = blocks[v]
            flush = f'if (dm_ww{i}) dm_flush(dm_out, dm_gl, uint({v}), dm_wv{i});'
            decl = f' dm_vertex_t dm_wv{i}; dm_init(dm_wv{i}); bool dm_ww{i} = false;'
            edits.append((s0 + 1, s0 + 1, decl))
            first_v = min(a.start() for a, w, _ in vstores if w == v)
            for r in re.finditer(r'\breturn\s*;', body_text[first_v:s1]):
                p = first_v + r.start()
                edits.append((p, p, '{ ' + flush + ' '))
                edits.append((p + len(r[0]), p + len(r[0]), ' }'))
            edits.append((s1, s1, '    ' + flush + '\n'))
    else:
        return None, f'vertex numbers {[v for v in variables if not numbers[v]]} are not lane + 32j, and their variables write different components'
    for a in acc:
        if a[2]: continue
        r = b.word(a[1])
        if r[0] == 'const':
            if vlo <= r[1] < vhi: return None, f'constant read {r[1]} of the vertex blocks'
            edits.append((a.start(), a.end(), f'{mem}[{_rm(r[1], vlo, vhi, vlen, zw)}]'))
        else:
            if r[0] == 'off' and r[1] >= vhi * 4: pass
            elif a.start() > first: return None, f'read {mem}[{a[1]}] after the first vertex store'
            elif _loopy(body_text, a.start()): return None, f'read {mem}[{a[1]}] in a loop'
            edits.append((a.start(), a.end(), f'{mem}[dm_rm(uint({a[1]}))]'))
    for c in re.finditer(r'dmsh_shared_store8_\d+\((_\d+), (_\d+), ' + re.escape(mem) + r'\)', body_text):
        r = b.byte(c[1])
        if r[0] == 'constb' and not vlo * 4 <= r[1] < vhi * 4: continue
        if r[0] == 'off' and r[1] >= vhi * 4: continue
        return None, f'byte store at {c[1]} not shown outside the vertex blocks'
    if re.search(r'&' + re.escape(mem) + r'\[(?!0\])', body_text): return None, 'a pointer into the stage memory'
    # the body's text with the edits and its new parameters
    nb = body_text
    for s, e, rep in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True): nb = nb[:s] + rep + nb[e:]
    extra = ', '.join(f'thread dm_vertex_t& dm_vo{j}' for j in slots) if mode == 'slot' else 'thread dm_mesh_t& dm_out, bool dm_gl'
    nb = re.sub(r'threadgroup spvUnsafeArray<uint, ' + str(words) + r'>& ' + mem + r'\)', f'threadgroup spvUnsafeArray<uint, {nw}>& {mem}, {extra})', nb, count=1)
    head_end = msl.find('[[mesh]] void main0(')
    head = msl[be + 1:head_end]
    pre = msl[:bs]
    pre = re.sub(r'threadgroup spvUnsafeArray<uint, ' + str(words) + r'>&', f'threadgroup spvUnsafeArray<uint, {nw}>&', pre)
    pre = re.sub(r'\(\(threadgroup uchar\*\)&' + mem + r'\[0\]\)\[uint\((_\d+)\)\]', lambda q: f'((threadgroup uchar*)&{mem}[0])[dm_rmb(uint({q[1]}))]', pre)
    macros = (f'static inline uint dm_rm(uint x) {{ return x < {vlo}u ? x : (x >= {vhi}u ? x - {vlen}u : {zw}u); }}\n'
              f'static inline uint dm_rmb(uint x) {{ return x < {vlo * 4}u ? x : (x >= {vhi * 4}u ? x - {vlen * 4}u : {zw * 4}u); }}\n')
    inc = pre.find('using namespace metal;\n') + len('using namespace metal;\n')
    pre = pre[:inc] + macros + pre[inc:]
    tail = msl[head_end:]
    init = re.sub(r'as_type<float>\(' + mem + r'\[b \+ \d+u\]\)', '0.0', sets)
    zm = re.search(r'        (v\.position\.z = .*;)\n        dm_out\.set_vertex\(n, v\);', tail)
    zfix = zm[1] if zm else ''
    if mode == 'writer':
        head += ('static inline __attribute__((always_inline)) void dm_init(thread dm_vertex_t& v)\n{\n' + init.replace('        v.', '    v.') + '}\n'
                 'static inline __attribute__((always_inline)) void dm_flush(thread dm_mesh_t& dm_out, bool dm_gl, uint n, dm_vertex_t v)\n{\n'
                 f'    if (n >= {nv}u) return;\n' + (f'    if (dm_gl) {zfix}\n' if zfix else '') + '    dm_out.set_vertex(n, v);\n}\n')

    def entry(t):
        gl = 'void main0(' in t.split('\n', 1)[0]
        t = t.replace(f'threadgroup spvUnsafeArray<uint, {words}> {mem};', f'threadgroup spvUnsafeArray<uint, {nw}> {mem};')
        fm = re.search(r'    for \(uint i = (\w+); i < ' + str(words) + r'u; i \+= 32u\) ' + mem + r'\[i\] = 0u;\n    threadgroup_barrier\(mem_flags::mem_threadgroup\);\n'
                       r'(?:    for \(uint i = \w+; i < (\d+)u; i \+= 32u\) ' + mem + r'\[(\d+)u \+ i\] = dm_payload\.w\[i\];\n    threadgroup_barrier\(mem_flags::mem_threadgroup\);\n'
                       r'    if \(\w+ == 0u\) \{ ' + mem + r'\[(\d+)\] = (\w+); ' + mem + r'\[(\d+)\] = \w+; \}\n'
                       r'|    if \(\w+ == 0u\) ' + mem + r'\[(\d+)\] = (dm_first\[0\] \+ \w+);\n)'
                       r'    threadgroup_barrier\(mem_flags::mem_threadgroup\);\n', t)
        if not fm: raise ValueError('fill not recognised')
        L = fm[1]
        if fm[2]:
            pay, inp, wg, tg, i0 = int(fm[2]), int(fm[3]), int(fm[4]), fm[5], int(fm[6])
            fill = (f'    for (uint i = {L}; i < {nw}u; i += 32u) {mem}[i] = (i == {wg}u || i == {i0}u) ? {tg} : '
                    f'((i >= {inp}u && i < {inp + pay}u) ? dm_payload.w[i - {inp}u] : 0u);\n')
        else:
            wg, val = int(fm[7]), fm[8]
            fill = f'    for (uint i = {L}; i < {nw}u; i += 32u) {mem}[i] = i == {wg}u ? {val} : 0u;\n'
        fill += '    threadgroup_barrier(mem_flags::mem_threadgroup);\n'
        decl = ''.join(f'    dm_vertex_t dm_vo{j};\n' + init.replace('        v.', f'    dm_vo{j}.') for j in slots)
        t = t[:fm.start()] + fill + decl + t[fm.end():]
        args = ', '.join(f'dm_vo{j}' for j in slots) if mode == 'slot' else f'dm_out, {"true" if gl else "false"}'
        t = re.sub(r'(dm_stage_body\([^;]*), ' + mem + r'\);', lambda q: q[1] + f', {mem}, {args});', t, count=1)
        cm = re.search(r'    for \(uint n = \w+; n < ' + str(nv) + r'u; n \+= 32u\)\n    \{\n        uint b = [^\n]*\n        dm_vertex_t v;\n(?:        v\.\w+ = .*;\n)+((?:        v\.position\.z = .*;\n)?)        dm_out\.set_vertex\(n, v\);\n    \}\n', t)
        if not cm: raise ValueError('copy-out not recognised')
        vout = ''.join(f'    if ({L} + {32 * j}u < {nv}u)\n    {{\n        dm_vertex_t v = dm_vo{j};\n{cm[1]}        dm_out.set_vertex({L} + {32 * j}u, v);\n    }}\n' for j in slots)
        t = t[:cm.start()] + vout + t[cm.end():]
        t = re.sub(r'min\(' + mem + r'\[(\d+)\] >> 24', lambda q: f'min({mem}[{int(q[1]) - vlen}] >> 24', t)
        t = re.sub(r'uint at = (\d+)u \+ n;', lambda q: f'uint at = {int(q[1]) - vlen * 4}u + n;', t)
        t = re.sub(r'uint b = (\d+)u \+ \(n / 32u\) \* (\d+)u \+ n % 32u;\n        dm_prim_t p;', lambda q: f'uint b = {int(q[1]) - vlen}u + (n / 32u) * {q[2]}u + n % 32u;\n        dm_prim_t p;', t)
        return t

    parts = re.split(r'(?=\[\[mesh\]\] void main0)', tail)
    try:
        tail = ''.join(entry(p) if p.startswith('[[mesh]]') else p for p in parts)
    except ValueError as e:
        return None, str(e)
    if re.search(re.escape(mem) + r'\[b \+', tail): return None, 'a staged vertex read is left in the wrapper'
    return pre + head + nb + '\n' + tail, {'mode': mode, 'words': words, 'new_words': nw, 'nv': nv, 'vars': len(variables), 'stores': len(vstores)}


def _common_block(text, pos):
    """(start of the innermost block holding every position, its closing brace) by brace depth."""
    stacks = []
    for p in pos:
        st = []
        for m in re.finditer(r'[{}]', text[:p]):
            if m[0] == '{': st.append(m.start())
            elif st: st.pop()
        stacks.append(st)
    common = stacks[0]
    for st in stacks[1:]:
        n = 0
        while n < min(len(common), len(st)) and common[n] == st[n]: n += 1
        common = common[:n]
    if not common: return None
    s0 = common[-1]
    d = 0
    for m in re.finditer(r'[{}]', text[s0:]):
        d += 1 if m[0] == '{' else -1
        if d == 0: return s0, s0 + m.start()
    return None


def _rm(n, vlo, vhi, vlen, zw):
    return n if n < vlo else (n - vlen if n >= vhi else zw)

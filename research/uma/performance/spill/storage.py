import re
def storage(src):
    # Compile-only ordinary dense bindings. Replace guarded reads by the logical index.
    lines=[]
    for line in src.splitlines(True):
        if 'dmsh_sparse_storage_load(' in line and 'spvDescriptorSet0' in line:
            m=re.search(r'dmsh_sparse_storage_load\(\w+, uint\((\w+)\), .*?spvDescriptorSet0\.([vfc]p)_c27\)._m0\[(\d+)\], ',line)
            assert m,line[:100]
            index,stage,slot=m.groups()
            var=stage+'_s'+str(int(slot)-16)
            if '._m0[' in line[m.end():]:
                assert 'spvDescriptorSet0.'+var+')' in line[m.end():]
            depth=1
            for pos in range(line.index('(',m.start())+1,len(line)):
                depth+=(line[pos]=='(')-(line[pos]==')')
                if not depth:break
            assert not depth
            line=line[:m.start()]+f'(*spvDescriptorSet0.{var})._m0[{index}]'+line[pos+1:]
        lines.append(line)
    return ''.join(lines)

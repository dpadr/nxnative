"""Run alongside baseline.py with the OoT work directory as argument."""
import baseline
from math import isfinite

def activity(run):
    root = baseline.RUNS / run
    frames = {int(r['frame']): {} for r in baseline.records(root, 'frames_attr')}
    keys = ('@args_enc', '@args_patch', '@args_reuse')
    for r in baseline.records(root, 'frames'):
        f, k = int(r['frame']), r['name']
        if f not in frames or k not in keys:
            continue
        value = float(r['value'])
        if k in frames[f] or not isfinite(value) or value < 0 or not value.is_integer():
            raise ValueError((run, f, k, value))
        frames[f][k] = int(value)
    full, patch, reuse = (sum(row[k] for row in frames.values()) for k in keys)
    n = len(frames)
    requests = full + patch + reuse
    print(f'{run} {n} {full} {patch} {reuse} {requests/n:.2f} '
          f'{100*reuse/requests:.2f} {100*patch/requests:.2f} '
          f'{500000*n/(full+patch):.1f} {500000*n/full:.1f}')

if __name__ == '__main__':
    print('capture frames full patch reuse requests/frame reuse% patch% ns_per_full_or_patch ns_per_full')
    for run in baseline.SETS:
        activity(run)

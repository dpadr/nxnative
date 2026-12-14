// T-348 (translator-layer-ledger): IR snapshot counts for the per-layer ledger. Research build only (the toolkit's
// patched copy of the translator); never part of the chain. Off unless DMSH_IRDUMP names a file: then each snapshot
// appends one JSON line (phase, function, blocks, op counts by instruction and by storage kind, SSA live-at-once peak).
// Liveness counts every IR local as one 32-bit value (the IR is scalar), so 64-bit addresses count as two.
using Ryujinx.Graphics.Shader.IntermediateRepresentation;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace Ryujinx.Graphics.Shader.Translation
{
    static class IrLedger
    {
        static readonly string _path = Environment.GetEnvironmentVariable("DMSH_IRDUMP");
        public static bool On => !string.IsNullOrEmpty(_path);

        static IEnumerable<Operand> Locals(INode n, bool dests)
        {
            int c = dests ? n.DestsCount : n.SourcesCount;
            for (int i = 0; i < c; i++)
            {
                Operand o = dests ? n.GetDest(i) : n.GetSource(i);
                if (o != null && o.Type == OperandType.LocalVariable) yield return o;
            }
        }

        static IEnumerable<BasicBlock> Succ(BasicBlock b)
        {
            if (b.Next != null) yield return b.Next;
            if (b.Branch != null && b.Branch != b.Next) yield return b.Branch;
        }

        static int LivePeak(BasicBlock[] blocks)
        {
            int n = blocks.Length;
            var use = new HashSet<Operand>[n]; var def = new HashSet<Operand>[n]; var phiDef = new HashSet<Operand>[n];
            var phiUseFrom = new Dictionary<BasicBlock, HashSet<Operand>>[n];   // per block: phi operands coming from each predecessor
            var idx = new Dictionary<BasicBlock, int>();
            for (int i = 0; i < n; i++) idx[blocks[i]] = i;
            for (int i = 0; i < n; i++)
            {
                use[i] = new(); def[i] = new(); phiDef[i] = new(); phiUseFrom[i] = new();
                foreach (INode node in blocks[i].Operations)
                {
                    if (node is PhiNode phi)
                    {
                        foreach (var d in Locals(phi, true)) phiDef[i].Add(d);
                        for (int s = 0; s < phi.SourcesCount; s++)
                        {
                            Operand o = phi.GetSource(s); BasicBlock pb = phi.GetBlock(s);
                            if (o == null || o.Type != OperandType.LocalVariable) continue;
                            if (!phiUseFrom[i].TryGetValue(pb, out var set)) phiUseFrom[i][pb] = set = new();
                            set.Add(o);
                        }
                        continue;
                    }
                    foreach (var s in Locals(node, false)) if (!def[i].Contains(s)) use[i].Add(s);
                    foreach (var d in Locals(node, true)) def[i].Add(d);
                }
            }
            var liveIn = new HashSet<Operand>[n]; var liveOut = new HashSet<Operand>[n];
            for (int i = 0; i < n; i++) { liveIn[i] = new(); liveOut[i] = new(); }
            for (bool changed = true; changed; )
            {
                changed = false;
                for (int i = n - 1; i >= 0; i--)
                {
                    var outS = new HashSet<Operand>();
                    foreach (var sb in Succ(blocks[i]))
                    {
                        if (!idx.TryGetValue(sb, out int j)) continue;
                        foreach (var o in liveIn[j]) if (!phiDef[j].Contains(o)) outS.Add(o);
                        if (phiUseFrom[j].TryGetValue(blocks[i], out var pu)) outS.UnionWith(pu);
                    }
                    var inS = new HashSet<Operand>(outS); inS.ExceptWith(def[i]); inS.UnionWith(use[i]); inS.UnionWith(phiDef[i]);
                    if (!outS.SetEquals(liveOut[i]) || !inS.SetEquals(liveIn[i])) { liveOut[i] = outS; liveIn[i] = inS; changed = true; }
                }
            }
            int peak = 0;
            for (int i = 0; i < n; i++)
            {
                var live = new HashSet<Operand>(liveOut[i]); peak = Math.Max(peak, live.Count);
                for (var ln = blocks[i].Operations.Last; ln != null; ln = ln.Previous)
                {
                    if (ln.Value is PhiNode) break;
                    var ds = Locals(ln.Value, true).ToList();
                    int withDests = live.Count + ds.Count(d => !live.Contains(d));
                    peak = Math.Max(peak, withDests);
                    foreach (var d in ds) live.Remove(d);
                    foreach (var s in Locals(ln.Value, false)) live.Add(s);
                    peak = Math.Max(peak, live.Count);
                }
                live.UnionWith(phiDef[i]); peak = Math.Max(peak, live.Count);
            }
            return peak;
        }

        public static void Snap(object ctx, string phase, int func, BasicBlock[] blocks)
        {
            if (!On || blocks == null) return;
            var byInst = new SortedDictionary<string, int>(StringComparer.Ordinal);
            var byStorage = new SortedDictionary<string, int>(StringComparer.Ordinal);
            int ops = 0, phis = 0, locals = 0;
            var seen = new HashSet<Operand>();
            foreach (BasicBlock b in blocks)
                foreach (INode node in b.Operations)
                {
                    foreach (var d in Locals(node, true)) if (seen.Add(d)) locals++;
                    if (node is PhiNode) { phis++; continue; }
                    if (node is not Operation op) continue;
                    ops++;
                    string name = (op.Inst & Instruction.Mask).ToString();
                    byInst[name] = byInst.GetValueOrDefault(name) + 1;
                    if (op.StorageKind != StorageKind.None) { string k = name + "." + op.StorageKind; byStorage[k] = byStorage.GetValueOrDefault(k) + 1; }
                }
            var sb = new StringBuilder();
            sb.Append($"{{\"ctx\":{System.Runtime.CompilerServices.RuntimeHelpers.GetHashCode(ctx)},\"phase\":\"{phase}\",\"func\":{func},\"blocks\":{blocks.Length},\"ops\":{ops},\"phi\":{phis},\"locals\":{locals},\"live_peak\":{LivePeak(blocks)},\"by_inst\":{{");
            sb.Append(string.Join(",", byInst.Select(kv => $"\"{kv.Key}\":{kv.Value}")));
            sb.Append("},\"by_storage\":{");
            sb.Append(string.Join(",", byStorage.Select(kv => $"\"{kv.Key}\":{kv.Value}")));
            sb.Append("}}\n");
            lock (typeof(IrLedger)) File.AppendAllText(_path, sb.ToString());
        }
    }
}

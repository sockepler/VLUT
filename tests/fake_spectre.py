"""Stand-in for the Spectre executable in the characterization tests.

Reads the deck char_mos writes, evaluates the synthetic model of synth.py
and writes the psfascii files Spectre would: one per VDS value, signed the
way a simulator reports them (PMOS currents and voltages negative, gate
capacitance cross terms negative).  FAKE_SPECTRE_FAIL=1 makes it fail;
FAKE_SPECTRE_COUNT=<file> appends one line per invocation.
"""
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import synth  # noqa: E402

SI = {"u": 1e-6, "n": 1e-9, "": 1.0}


def main():
    scs, raw = sys.argv[1], sys.argv[sys.argv.index("-raw") + 1]
    if os.environ.get("FAKE_SPECTRE_COUNT"):
        with open(os.environ["FAKE_SPECTRE_COUNT"], "a") as f:
            f.write(scs + "\n")
    if os.environ.get("FAKE_SPECTRE_FAIL"):
        print("fake spectre: simulated failure")
        return 1
    deck = open(scs).read()
    lg, suffix = re.search(r"\blg=([0-9.eE+-]+)([un]?)", deck).groups()
    L = float(lg) * SI[suffix]
    dev = re.search(r"^M1 \(d g s b\) (\S+)", deck, re.M).group(1)
    pmos = re.search(r"^vd .* dc=(-?1)\*vds", deck, re.M).group(1) == "-1"
    vsb = abs(float(re.search(r"^vb .* dc=-?1\*(\S+)", deck, re.M).group(1)))
    temp = float(re.search(r"\btemp=(\S+)", deck).group(1))
    vds = [float(v) for v in re.search(
        r"param=vds values=\[([^\]]*)\]", deck).group(1).split()]
    vgs = np.array([float(v) for v in re.search(
        r"param=vgs values=\[([^\]]*)\]", deck).group(1).split()])
    os.makedirs(raw, exist_ok=True)
    for i, vd in enumerate(vds):
        m = synth.model(L, vsb, vd, vgs, synth.VTH0[dev])
        m["ids"] = m["ids"] * (1 + (temp - 27.0) / 100.0)   # marks the temp
        for p in ("cgs", "cgd", "cgb"):
            m[p] = -m[p]
        if pmos:
            for p in ("ids", "vth", "vdsat"):
                m[p] = -m[p]
        with open(os.path.join(raw, "swpvds-%03d_dcvgs.dc" % i), "w") as f:
            f.write('HEADER\n"PSFversion" "1.00"\nVALUE\n')
            for k, vg in enumerate(vgs):
                f.write('"vgs" %.9g\n' % vg)
                for p in synth.PARAMS:
                    f.write('"M1:%s" %.9e\n' % (p, m[p][k]))
            f.write("END\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

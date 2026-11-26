# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
List the flows in an MXL domain with their format, rate and head index.

    python examples/list_flows.py [domain]      (defaults to $MXL_DOMAIN)
"""

import sys

import mxl


def main():
    with mxl.Instance(sys.argv[1] if len(sys.argv) > 1 else None) as inst:
        print(f"domain {inst.domain}  tmpfs={inst.is_tmpfs}  libmxl {mxl.libmxl_version().full}")
        for fid, d in inst.flows():
            try:
                with inst.reader(fid) as rd:
                    c = rd.config
                    lag = "-" if rd.head_index is None else c.rate.current_index() - rd.head_index
                    shape = (f"{d.get('frame_width')}x{d.get('frame_height')}" if c.is_discrete and "frame_width" in d
                             else f"{c.channel_count} ch" if c.is_continuous else "")
                    print(f"{fid}  {c.format.name:5} {d.get('media_type', ''):14} {shape:10} @ {c.rate}"
                          f"  active={inst.is_active(fid)}  behind={lag}  {d.get('label', '')}")
            except mxl.MxlError as e:
                print(f"{fid}  <{e}>")


if __name__ == "__main__":
    main()

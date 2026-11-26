# py-mxl

Python bindings for the EBU DMF **Media eXchange Layer** ([libmxl](https://github.com/dmf-mxl/mxl)):
read and write video, data and audio flows in an MXL domain from Python. Grain access is
zero-copy, and the GIL is released whenever libmxl blocks.

```python
import mxl

with mxl.Instance("/dev/shm/mxl") as inst, inst.reader(flow_id) as rd:
    for g in rd.grains():
        frame = g.array("<u4")
```

## Compatibility

| py-mxl | libmxl | Python | Platforms |
| --- | --- | --- | --- |
| 0.2.x | 1.1.x, 1.2 (upstream `main`) | 3.10 – 3.13 | Linux x86-64 / arm64, macOS (Apple Silicon) |

libmxl 1.2's new *event flows* are reported as `DataFormat.EVENT`, but they can't be read or
written from Python yet.

## Where to go next

* **New here?** Start with [Installation](installation.md). It takes you from nothing to a running
  example in three steps.
* **Writing a filter or a player?** The [User guide](user-guide.md) explains the timing model, the
  memory rules and recovery.
* **Something broken?** Run `python -m mxl_doctor`, then see [Troubleshooting](troubleshooting.md).

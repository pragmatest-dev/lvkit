# Provenance

This document records how lvkit's knowledge of the LabVIEW VI format and of
LabVIEW primitive / vi.lib semantics was obtained. It exists to make lvkit's
clean-room posture explicit and verifiable.

## Summary

lvkit was developed **using only publicly available information**. During its
development:

- **No** LabVIEW or NI software was installed or run.
- **No** NI source code was accessed or used.
- **No** NI internal, non-public, or confidential/proprietary specifications or
  materials were accessed or used.
- **No** NI documentation prose or artwork is copied into or redistributed by
  lvkit.

lvkit is an independent project and is not affiliated with, authorized by,
endorsed by, or sponsored by National Instruments Corporation. LabVIEW, NI, and
National Instruments are trademarks of National Instruments Corporation.

## The only two inputs

Every piece of lvkit's understanding of the VI format and of LabVIEW semantics
comes from exactly two public sources, and nothing else:

1. **pylabview** — <https://github.com/mefistotelis/pylabview>, an independent,
   open-source project that parses the VI binary container format and extracts
   it to XML. lvkit **depends on** pylabview as an ordinary package dependency;
   it does not vendor or copy it. The XML that pylabview emits is lvkit's *only*
   window into the on-disk format — lvkit has no other view of the binary.

2. **Public NI documentation** — pages published openly on ni.com
   (e.g. the online LabVIEW reference at docs.ni.com / docs-be.ni.com), accessed
   with **no login, partner portal, or NDA gate**. These are consulted only to
   confirm the *identity and documented behavior* of primitives and
   standard-library VIs. Only facts — names, terminal roles/indices, documented
   behavior — are used. No documentation text or images are copied or
   redistributed. NI documentation is retrieved at runtime by the (optional)
   resolver skills, on the user's own machine; it is not bundled with lvkit.
   A catalog terminal's `name` is the label NI shows for it (a name, as the
   public pages and the public VI-Scripting node export give it); the Python
   name generated code uses is derived from it by lvkit's own rule.

## The primitive / vi.lib mappings are inferred, not authoritative

lvkit's mappings (in `src/lvkit/data/primitives.json` and
`src/lvkit/data/vilib/`) are **lvkit's own definitions**, produced **by
inference** from the two public inputs above. They are:

- **Open source and fully inspectable** — anyone can read exactly what lvkit
  believes each primitive/VI does and how that belief was formed.
- **Annotated with their reasoning** where applicable — many entries carry a
  note recording the public doc consulted, the observed terminal signature, or a
  `verified` / `guess_reason` marker.
- **Best-effort, not authoritative** — the mappings have been incorrect and
  corrected over time. That imperfection is a direct and expected consequence of
  having only public documentation and the pylabview XML to work from: an author
  with access to an internal or authoritative NI specification would not need to
  infer, and would not produce the guesses and later corrections that lvkit's
  history shows.

In other words, the open, inferential, and occasionally-wrong nature of these
definitions is itself evidence that they were derived from public information
and observation — not copied from any internal NI source.

### Driver mappings (e.g. NI-DAQmx)

lvkit's support for driver APIs such as NI-DAQmx is derived only from public
sources: the **published DAQmx documentation** (function and terminal names and
their documented behavior) mapped onto the **public `nidaqmx` Python library**
that NI distributes openly. **lvkit never had access to the actual DAQmx VIs,
and did not need them** — their internals are not the source of the mappings.

To confirm a terminal's ORDER (which connector-pane index carries which
parameter), lvkit observes the dataflow of VIs that *call* a DAQmx VI: the
caller's own wiring — read from the caller's XML — reveals which index receives
which wire. So a DAQmx VI is only ever seen indirectly, as a call inside another
VI used to verify terminal order; the mapping content itself comes entirely from
the public documentation and the public Python library.

## Not used / removed

- No NI-created artwork. Primitive glyphs are drawn procedurally by the render
  layer; the earlier NI-derived icon path was removed, and the packaging
  excludes any such asset.
- No NI documentation PDF or prose is bundled. Documentation is consulted from
  public ni.com pages at development/resolution time only.

## Sample corpus (test-only — never redistributed)

lvkit does not ship or commit any sample `.vi` files. The `samples/` directory
is `.gitignore`d; VIs used for testing are pulled on demand from each project's
own permissively-licensed upstream via `scripts/pull_samples.sh`. Every source
has a provable, permissive license (verified from the repo's own LICENSE file):

| Set | License | Source |
| --- | --- | --- |
| JKI-EasyXML | BSD-3-Clause | <https://github.com/JKISoftware/JKI-EasyXML> |
| JKI-VI-Tester | BSD-3-Clause | <https://github.com/JKISoftware/JKI-VI-Tester> |
| JKI-State-Machine | BSD-3-Clause | <https://github.com/JKISoftware/JKI-State-Machine> |
| JSONtext | BSD-2-Clause | <https://bitbucket.org/drjdpowell/jsontext> |
| LabVIEW-DAQ | MIT | <https://github.com/KL-Turner/LabVIEW-DAQ> |
| pylabview (test VIs) | MIT | <https://github.com/mefistotelis/pylabview> |
| DCAF-DAQModule | Apache-2.0 | <https://github.com/LabVIEW-DCAF/DAQModule> |
| DCAF-ModuleInterface | Apache-2.0 | <https://github.com/LabVIEW-DCAF/ModuleInterface> |
| DCAF-tagbus | BSD-2-Clause | <https://github.com/LabVIEW-DCAF/tagbus> |
| DCAF-Core | Apache-2.0 | <https://github.com/LabVIEW-DCAF/DCAF-Core> |
| G-CLI | BSD-2-Clause | <https://github.com/G-CLI/G-CLI> |
| Pico Technology LabVIEW examples (with the shared-VI submodule) | ISC | <https://github.com/picotech/picosdk-ni-labview-examples> · <https://github.com/picotech/picosdk-ni-labview-shared> |
| JDP-Common-Utilities | BSD-2-Clause | <https://bitbucket.org/drjdpowell/jdp-science-common-utilities> |
| measurement-plugin-labview | MIT | <https://github.com/ni/measurement-plugin-labview> |
| ni-labview-icon-editor | MIT | <https://github.com/ni/labview-icon-editor> |
| lv-flex-channel-examples | MIT | <https://github.com/illuminated-g/lv-flex-channel-examples> |
| LabVIEW-OOP-Classes | MIT | <https://github.com/ismet55555/LabVIEW-OOP-Classes> |
| actor-framework | MIT | <https://github.com/ni/actor-framework> |
| Event-Source-Actor | BSD-3-Clause | <https://github.com/Primary-Key/Event-Source-Actor> |
| configurable-af-example | 0BSD | <https://github.com/LabVIEW-Open-Source/configurable-af-example> |
| configurable-dqmh-example | 0BSD | <https://github.com/LabVIEW-Open-Source/configurable-dqmh-example> |
| grpc-labview | MIT | <https://github.com/ni/grpc-labview> |
| astemes-lunit | MIT | <https://github.com/astemes/astemes-lunit> |
| astemes-triarc-framework | MIT | <https://github.com/astemes/astemes-triarc-framework> |
| LabVIEW-DVR-Collections | MIT | <https://github.com/fisothemes/LabVIEW-DVR-Collections> |
| Tree-Map-API | BSD-3-Clause | <https://github.com/SoftwareMinimalist/Tree-Map-API> |
| niveristand-engine-simulation-toolkit-fpga-ip | MIT | <https://github.com/ni/niveristand-engine-simulation-toolkit-fpga-ip> |
| PLL-on-FPGA | MIT | <https://github.com/Lippitz-Lab/PLL-on-FPGA> |
| FPGA-Based-Radar-Back-End | MIT | <https://github.com/santiagoelianm/FPGA-Based-Radar-Back-End> |
| labview_book | MIT | <https://github.com/ruanqizhen/labview_book> |
| isoSTED | Apache-2.0 | <https://github.com/bewersdorflab/isoSTED> |
| aws-toolkit | MIT | <https://github.com/ni/aws-toolkit> |
| JKI-State-Machine-Objects | BSD-3-Clause | <https://github.com/JKISoftware/JKI-State-Machine-Objects> |
| Instant-FLIM-Control | Apache-2.0 | <https://github.com/yzhang34/Instant-FLIM-Control> |
| Instrument-Framework | BSD-3-Clause | <https://github.com/levylabpitt/Instrument-Framework> |
| LabVIEW-Queue | MIT | <https://github.com/rcpacini/LabVIEW-Queue> |
| OpenG Toolkit | BSD-3-Clause (OSI) | <https://sourceforge.net/projects/opengtoolkit/> · <https://www.vipm.io/package/openg.org_lib_openg_toolkit/> |

VIs whose provenance/licensing cannot be established are not used and are never
committed or rendered into any published artifact.

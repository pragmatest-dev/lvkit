# lvnet spec evidence

The receipts `netlist-language.md` cites: the sample VIs it numbers, and the tally
scripts it names. Each script's docstring gives its usage. They read lvkit's graph or
the extracted XML of the sample corpus (`scripts/pull_samples.sh`), one VI or a capped
sample at a time.

## Sample VIs

`VI N` and `N.verbose.txt` / `N.terse.txt` in the spec are `lvkit describe --format lvnet`
(`-v` for verbose) of these VIs, paths relative to the samples folder
(`.lvkit/cache/samples/`), rendered at commit `ad8c0d64`:

| N | VI |
|---|---|
| 1 | `JKI-VI-Tester/source/Classes/TestCase/shortDescription.vi` |
| 2 | `JKI-VI-Tester/source/Project API/Project Open VI Tester.vi` |
| 3 | `JKI-VI-Tester/source/User Interfaces/Graphical Test Runner/Graphical Test Runner Support/Graphical Test Runner - Get Version.vi` |
| 4 | `actor-framework/Core/ActorFramework/Launch Nested Actor Msg/Do.vi` |
| 5 | `actor-framework/Providers/MessageMakerProvider/Item_Interface.vi` |
| 6 | `actor-framework/Providers/MessageRescripter/Classes/Concrete Message Rescripter/Create Class.vi` |
| 7 | `measurement-plugin-labview/Source/Generator/Create Measurement Client.vi` |
| 8 | `measurement-plugin-labview/Source/Tests/Tests.Runtime/Measurement Server/Get Connections/test_OneSessTwoPinOneInstrTwoSiteReservation_CallNiDigitalGetConnections1Pin1Connection_ReturnsOneConnection.vi` |
| 9 | `measurement-plugin-labview/Source/gRPC/Generated APIs/ni/measurementlink/measurement/v2/RPC Messages/RichToFlatgoogle_protobuf_SourceContext.vi` |
| 10 | `ni-labview-icon-editor/resource/plugins/NIIconEditor/Class/FakedArray/GET/GET_Icon.vi` |
| 11 | `ni-labview-icon-editor/resource/plugins/NIIconEditor/Miscellaneous/Icon Editor/PictureControl_MouseUp.vi` |
| 12 | `ni-labview-icon-editor/vi.lib/LabVIEW Icon API/lv_icon/Classes/Icon/GET_UserLayers.vi` |
| 13 | `DCAF-DAQModule/source/editor node/Export.vi` |
| 14 | `DCAF-DAQModule/source/module/configuration/Read Data Rate.vi` |
| 15 | `DCAF-DAQModule/source/testing/Runtime test.vi` |
| 16 | `OpenG/extracted/File Group 0/user.lib/_OpenG.lib/array/array.llb/Empty 1D Array (Boolean)__ogtk.vi` |
| 17 | `OpenG/extracted/File Group 0/user.lib/_OpenG.lib/array/array.llb/Slice 1D Array (I08)__ogtk.vi` |
| 18 | `OpenG/extracted/File Group 0/user.lib/_OpenG.lib/lvdata/lvdata.llb/LVOOP Is Same Or Descendant Class__ogtk.vi` |
| 19 | `picosdk-ni-labview-examples/ps2000/PicoScope2000Lib/PicoScope2000IsReady.vi` |
| 20 | `picosdk-ni-labview-examples/ps5000a/PicoScope5000aExampleAWG.vi` |
| 21 | `picosdk-ni-labview-examples/shared/ErrorhandlerCloseUnits/Errorhandlerusbpt104Close.vi` |
| 22 | `JSONtext/Exclude from VIPM/Test/TEST Variant to Flattened String (special).vi` |
| 23 | `JSONtext/Set Item.vi` |
| 24 | `JSONtext/support/Get SGL.vi` |
| 25 | `grpc-labview/labview source/Client Server Support New/Client Template/RPC Messages/Get Value for package_template_enum.vi` |
| 26 | `grpc-labview/labview source/Client Server Support New/gRPC Scripting Tools/Top Level API/UpdateLibraryFromTemplate.vi` |
| 27 | `grpc-labview/tests/Deprecated/Protobuf/SimplePackUnpack.vi` |
| 28 | `configurable-dqmh-example/source/LabVIEW Data/DQMH Module Templates/Source/Delacor/ConfigurableQMH/Close Module.vi` |
| 29 | `configurable-dqmh-example/source/LabVIEW Data/DQMH Module Templates/Source/Delacor/ConfigurableQMH/Module Did Init.vi` |
| 30 | `configurable-dqmh-example/source/LabVIEW Data/DQMH Module Templates/Source/Delacor/ConfigurableQMH/Synchronize Caller Events.vi` |
| 31 | `JKI-VI-Tester/source/Classes/TestCase/run.vi` |
| 32 | `JKI-VI-Tester/source/User Interfaces/Estimate Test Coverage/Estimate Test Coverage Support/Create Bar Graph.vi` |
| 33 | `JKI-VI-Tester/source/User Interfaces/Graphical Test Runner/Graphical Test Runner - Main UI - .vi` |

`BD XML :n`, `FP XML :n` and `vi.xml :n` are lines of that VI's extracted XML
(`vi_BDHb.xml`, `vi_FPHb.xml`, `vi.xml`), which `lvkit.extractor.extract_vi_xml` writes
to the cache (`extractor.global_cache_root()`). `EX/<root>/vi-<hash>` is that cache
folder: `<root>` keys the source root, `<hash>` the file's content.

## Tally data

`pn_rows.tsv` (not committed: 3,569 rows, 844 KB) has one row per Property Node and
Invoke Node of the extracted corpus (one copy per distinct block diagram). Write it with
`pn_tally.py <extract folder> pn_rows.tsv`, the extract folder being the sample
project's `extract/` folder in the cache; `exact_classes.py`, `omid.py --tally` and
`refvsrow.py` read it. `exact_classes.py` also reads NI's public VI Server Class Hierarchy page, saved
as JSON from
`https://docs-be.ni.com/api/bundle/labview-api-ref/page/properties-and-methods/vi-server/class-hierarchy.html`.

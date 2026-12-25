# Glossary

The words LVKit uses in a particular way. LabVIEW's own words mean what they mean in LabVIEW.

| Word | Meaning | More |
|---|---|---|
| Blast radius | Every VI that depends on a given VI, directly or through others. | [read](../explore-a-project/what-breaks-if-i-change-this.md) |
| Block diagram render | A picture of a block diagram or front panel that LVKit draws from the saved file. | [read](../understand-a-vi/view-a-block-diagram.md) |
| Cache | The folder outside your project where LVKit keeps unpacked VIs and indexes. | [read](../reference/cache.md) |
| Callers, callees | The VIs that call a VI, and the VIs it calls. | [read](../reference/callers.md) |
| Dependency | A file a VI uses: a subVI, class, library or type definition. | [read](where-lvkit-looks-for-subvis.md) |
| Describe | A text account of a VI: its connector pane, properties and what is on the block diagram. | [read](../understand-a-vi/describe-a-vi.md) |
| Diff | A comparison of two versions of a VI or control. | [read](../review-changes/compare-two-vis.md) |
| Exit code | The number a command returns: 0 complete, 1 stopped, 2 usage error, 3 partial. | [read](when-something-is-missing.md) |
| Gap | A part of a VI that LVKit cannot convert to Python. | [read](../convert-to-python/finish-the-gaps.md) |
| Generate | To write Python from a VI. Experimental. | [read](../convert-to-python/what-you-get.md) |
| Index | A stored set of facts about every VI in a project, used to answer project-wide questions. | [read](../explore-a-project/ask-questions-about-a-project.md) |
| Library folders | LabVIEW's `vi.lib`, `user.lib` and `instr.lib`, which you can point LVKit at. | [read](where-lvkit-looks-for-subvis.md) |
| `.lvkit/` | The folder in your project for your own mappings, which LVKit reads before its own. | [read](../reference/setup.md) |
| lvnet | A text form of a VI that shows its wiring, for reading and for diffs. | [read](../reference/lvnet.md) |
| Mapping | The entry that tells LVKit what a primitive or `vi.lib` VI is and how to convert it. | [read](../convert-to-python/finish-the-gaps.md) |
| MCP server | The program that lets an AI assistant call LVKit. | [read](../work-with-ai-agents/connect-your-agent.md) |
| Partial | A run that produced output but could not do all of it. | [read](when-something-is-missing.md) |
| Primitive | A built-in LabVIEW function node, identified in the file by a number (`primResID`). | [read](../convert-to-python/finish-the-gaps.md) |
| Problem | Something LVKit could not do, reported with the VI, stage and reason. | [read](../reference/problems.md) |
| Project root | The folder LVKit treats as your project, found from a `.lvproj`, `.git` or `.lvkit`, else the folder of the VI. | [read](../explore-a-project/index.md) |
| Query | A read-only SQL question asked of the index. | [read](../reference/query.md) |
| Skill | An instruction file that tells a coding assistant how to do a job with LVKit. | [read](../work-with-ai-agents/agent-skills.md) |
| Source map | A file saying which block diagram node each line of generated Python came from. | [read](../reference/generate.md) |
| VI search path | Where LVKit looks for a file that is not at its recorded path. | [read](../reference/subvi-resolution.md) |

## Next

[How LVKit reads a VI](how-lvkit-reads-a-vi.md) · [When something goes wrong](when-something-goes-wrong.md)

# Docs style and page map

How the public docs (`docs/`, published at pragmatest.com/lvkit/docs) are organised and written. TesterKit's docs follow the same approach, so the two sites read alike.

The reader is a LabVIEW developer or test engineer with VIs to read, review or move. They know LabVIEW well, use a terminal when they must, and may never have used git, Python packaging or an AI agent.

## Organisation

1. The sidebar is organised by what the reader wants to do, not by page type. Each section is a folder with an `index.md` that says what the section is for and lists its pages in reading order; the website takes the sidebar order from those links.
2. Each topic has one home. Other pages link to it and do not explain it again.
3. Reference is for lookup: full flag lists, output formats, schemas. A topic page never repeats a flag table.

| Section | For |
|---|---|
| `get-started/` | Decide whether LVKit fits, install it, see a first result |
| `understand-a-vi/` | Read one VI, class or library |
| `review-changes/` | See what changed between two versions |
| `explore-a-project/` | Ask questions about a whole project |
| `work-with-ai-agents/` | Give an AI agent access to VIs |
| `convert-to-python/` | Generate Python and finish it |
| `fundamentals/` | How LVKit reads files, what it does when something is missing, words |
| `reference/` | Every command, format and setting |

## Clarity

1. One page answers one question. Cut what does not answer it.
2. Every page opens by saying what the thing is and why the reader would want it, and says when not to use it.
3. Say what happens, then the setting that causes it. Leave out how the code does it.
4. Show the failure too. A reader usually arrives because something failed.
5. Define an LVKit word, or link it, the first time it appears.
6. Surprises go in one "Good to know" list at the end, each starting with the rule in bold.
7. About 300 to 550 words plus code.

## Tone and words

1. Talk to the reader as "you". State facts flatly: no "typically", "simply", "powerful", "seamless".
2. Give the reason when a rule looks odd.
3. Do not sell, and do not explain LabVIEW to a LabVIEW developer.
4. Use LabVIEW's words: block diagram, front panel, connector pane, terminal, shift register, tunnel, Bundle By Name, type definition. Never compiler or file-format jargon.
5. The product is "LVKit" in prose; the command is `lvkit`.
6. Headings say what the reader wants to do. Tables for choices and settings, sentences for reasons.

## Proof

1. Every example is run as written and its real output is pasted. Leave out lines with `…`; never edit the lines that stay.
2. Every other claim is checked against the code.
3. Examples use [JKI VI Tester](https://github.com/JKISoftware/JKI-VI-Tester) (BSD licence), which the reader can clone.
4. Finish with a pass that only deletes.

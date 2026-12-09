"""The descriptions of the JSON Schema, in LabVIEW's words: one for every
definition, and one for each property whose meaning its name does not give."""

from __future__ import annotations

DESCRIPTIONS: dict[str, str] = {
    "AccessMode": (
        "Which end of a property or variable a node taps: a read (an output terminal) "
        "or a write (an input terminal)."
    ),
    "ApplicationEventSource": "An event source that is the application.",
    "BorderNodeSettings": (
        "The settings of an In Place Element Structure's border node: its side and its "
        "pair."
    ),
    "CallLibrarySettings": (
        "The settings of a Call Library Function Node: calling convention, library, "
        "function name and thread."
    ),
    "CallThread": "The thread a Call Library Function Node runs in.",
    "CallingConvention": "The calling convention of a Call Library Function Node.",
    "CaseMatch": (
        "One value or range a case frame matches: the value itself, or an object with "
        "the range's lower and upper end."
    ),
    "CaseOutputSource": (
        "What one case frame drives into a case output tunnel: the wire and the "
        "frame's place."
    ),
    "CaseOutputTunnel": (
        "A case output tunnel: the value of the case that ran, with the source each "
        "frame drives into it."
    ),
    "CaseSettings": "The settings of a Case Structure.",
    "ClassContext": (
        "The LabVIEW class a VI is a method of: its owner, parent, version and the "
        "method's scope."
    ),
    "Component": (
        "A subVI or function used by the VI, declared once with its terminals."
    ),
    "ComponentPort": (
        "One terminal of a component: its name and type, and whether the VI records "
        "it."
    ),
    "CompoundMode": "The mode of a Compound Arithmetic function.",
    "ConnectorPane": "The VI's connector pane: its pattern and its terminals.",
    "ConnectorPaneTerminal": (
        "One terminal of a connector pane: the control or indicator, its type and "
        "wiring rule, and its saved default value."
    ),
    "Constant": "A constant on the block diagram, with its type and its value.",
    "ConstantSource": (
        "A wire driven by a constant, carrying the constant's type and value."
    ),
    "Control": "A control on the VI's front panel that feeds the block diagram.",
    "ControlRead": "The block diagram terminal of a control read inside a structure.",
    "ControlSource": "A wire driven by a front-panel control's block diagram terminal.",
    "DefaultValue": (
        "What an unwired input or tunnel holds: a value of its type, a documented "
        "behavior, or unknown."
    ),
    "Dependency": (
        "A file the VI uses: a subVI, a type definition, a class, a library or an "
        "assembly, with its stored path."
    ),
    "DisabledState": (
        "Whether a control is enabled, disabled or disabled and grayed out."
    ),
    "ErrorCase": (
        "Which case of an error cluster selector a frame is: no error or error."
    ),
    "Event": "One event an Event Structure frame handles.",
    "ExecSystem": "The execution system a VI runs in.",
    "ExecutionProps": (
        "The VI's Execution properties: priority, reentrancy, execution system and run "
        "options."
    ),
    "ExpressConfiguration": (
        "An Express VI's saved configuration: its controls and their values."
    ),
    "ExpressControl": (
        "One control of an Express VI's configuration, with its type and value."
    ),
    "ExpressViSettings": "The settings of an Express VI node.",
    "FeedbackNode": (
        "A Feedback Node: its initial value, its recurring input, and its settings."
    ),
    "FeedbackSettings": "The settings of a Feedback Node: the delay and its label.",
    "FeedbackSource": "A wire driven by a Feedback Node.",
    "ForLoopSettings": (
        "The settings of a For Loop: its stop condition and parallelism."
    ),
    "Frame": (
        "One frame of a structure: a case, an event, a sequence frame, or a loop's "
        "body."
    ),
    "FrameOutputTunnel": "What a Stacked Sequence frame writes to an output tunnel.",
    "FrontPanelEventSource": "An event source that is a front-panel control.",
    "FrontPanelFreeLabel": "A free label on the front panel.",
    "FrontPanelPane": "A pane of the front panel that an event names.",
    "FunctionSettings": (
        "The settings of a function node, with its right-click options by their names."
    ),
    "InPlaceBorderSide": (
        "The side of an In Place Element Structure a border node is on."
    ),
    "Indicator": "An indicator on the VI's front panel and the wire that drives it.",
    "IndicatorWrite": "An indicator written inside a structure.",
    "InstanceProps": "The Instance properties of a polymorphic VI's instance.",
    "KindProps": (
        "What kind of VI this is: a type definition, a dynamic dispatch method, source "
        "only."
    ),
    "LockState": "Whether the VI is unlocked, locked or protected by a password.",
    "LoopCondition": "The condition a loop stops on: if true or if false.",
    "LoopOutputTunnel": (
        "A loop output tunnel: the value leaving the loop, by the tunnel's mode."
    ),
    "MechanicalAction": "The mechanical action of a Boolean control.",
    "Node": (
        "A node on the block diagram: a subVI call, a function, a property or invoke "
        "node and so on, with its terminals."
    ),
    "NodeInput": (
        "One input terminal of a node: its name and type, and the wire that feeds it "
        "or its default."
    ),
    "NodeKind": "The kind of a node: subVI, function, Property Node and so on.",
    "NodeOutput": "One output terminal of a node: the wire it drives and its type.",
    "NodeTerminalSource": "A wire driven by a terminal of a node.",
    "NodeType": "The kind of file a project item is.",
    "PaneEventSource": "An event source that is a pane of the front panel.",
    "Priority": "The priority a VI runs at.",
    "PropertyAccess": (
        "One property or method a Property Node or Invoke Node reads or writes."
    ),
    "Reentrancy": (
        "Whether a VI is non reentrant, shares clones or preallocates clones."
    ),
    "ReferenceTarget": (
        "What a reference node refers to: this VI, this application, a static VI or a "
        "control."
    ),
    "RegisteredEventSource": "An event source that is a registered event.",
    "SavedTag": "A tag the VI saves with its file: its name and its value, a Variant.",
    "SequenceLocal": "What a Stacked Sequence frame writes to a sequence local.",
    "SequenceLocalUnreadable": (
        "A sequence local whose source lvkit could not read, with the reason."
    ),
    "SharedVariableSettings": (
        "The settings of a Shared Variable node: the variable's path."
    ),
    "ShiftRegister": (
        "A shift register: the value fed back to the next iteration, and the wire into "
        "its right terminal."
    ),
    "Structure": (
        "A structure on the block diagram: a case, loop, sequence, event, disable or "
        "In Place Element Structure, with its frames, terminals and output tunnels."
    ),
    "StructureBorder": (
        "One terminal on a structure's border: a tunnel, a shift register or a loop "
        "terminal, with its type and the wire feeding it."
    ),
    "StructureBorderSide": (
        "Whether a structure border terminal is where a value enters or leaves."
    ),
    "StructureTerminalSource": (
        "A wire driven by a structure's border terminal, a tunnel or a shift register "
        "for example."
    ),
    "ThisVIEventSource": "An event source that is this VI.",
    "ToolbarProps": "Which toolbar buttons the VI hides.",
    "TunnelType": "The type a structure's tunnel is declared with.",
    "Type": (
        "A LabVIEW data type. kind is the type's word (Boolean, I32, DBL, String, "
        "Array, Cluster, Enum, a refnum kind and so on) and the other keys are the "
        "ones that kind uses."
    ),
    "TypeSpecialization": (
        "One accepted subdiagram of a Type Specialization Structure in a malleable VI."
    ),
    "TypedefRef": (
        "A typedef or class a control uses: its stored path and whether it is strict."
    ),
    "TypedefStatus": (
        "Whether a control is not a type definition, a type definition or a strict "
        "type definition."
    ),
    "UnresolvedSource": "A wire whose source node is not in this VI's description.",
    "UnstoredEventSource": (
        "An event source the file does not store, given by its event code."
    ),
    "VIHealth": "Whether the VI is broken and the nodes and links that break it.",
    "VIProperties": (
        "The VI's properties: its version and type, locking, and its Execution, "
        "Window, Toolbar and Instance properties."
    ),
    "Value": (
        "A value as JSON holds it: true or false, a number, a string, a list or an "
        "object. The type beside it says which."
    ),
    "Variant": (
        "A LabVIEW Variant: the type and value it holds, and its attributes (each a "
        "name and another Variant)."
    ),
    "WhileLoopSettings": "The settings of a While Loop: its stop condition.",
    "WindowBehavior": (
        "The window behavior of the front panel: default, floating, floating auto hide "
        "or modal."
    ),
    "WindowProps": "The VI's Window Appearance and Window Size properties.",
    "WiringRequirement": (
        "Whether a terminal is required, recommended or optional, as the connector "
        "pane records it."
    ),
}

PROPERTY_DESCRIPTIONS: dict[str, str] = {
    "Type.kind": (
        "The type's word: a numeric type (I32, DBL), Boolean, String, Path, TimeStamp, "
        "Variant, Error, Array, Cluster, Enum, Ring, a refnum kind (QueueRefnum), "
        "Class, a waveform kind, or Unknown."
    ),
    "Type.typedef": (
        "The type definition this type is a copy of: its name and the path the VI "
        "stores for its file."
    ),
    "Type.class": (
        "The LabVIEW class this type is: its name and the path the VI stores for its "
        "file."
    ),
    "Type.element": "The element type of an array, a set or a reference.",
    "Type.key": "The key type of a map.",
    "Type.value": "The value type of a map.",
    "Type.dimensions": "The number of dimensions of an array.",
    "Type.dimension_sizes": (
        "The size of each dimension of an array constant, null where it is not stored."
    ),
    "Type.element_default": "The array's saved element value.",
    "Type.fields": "The fields of a cluster, in order.",
    "Type.representation": "The integer representation of an enum.",
    "Type.items": "The items of an enum or ring: each name with its number.",
    "Type.tag_code": "The kind of a tagged reference.",
    "Type.stored_kind": (
        "The reference kind as the file stores it, when it has no LabVIEW name."
    ),
    "Type.server_class": "The VI Server class of a reference.",
    "Type.rows": "The events of an Event Registration refnum, one row each.",
    "Type.pattern": "The connector pane pattern number.",
    "Type.slots": "The used terminals of a connector pane.",
    "Type.flavor": "The kind of measurement data, as the file stores it.",
    "Type.unit": "The physical unit of a number: each base unit with its power.",
    "Type.signed": "Whether a fixed-point number is signed.",
    "Type.word_length": "The word length in bits of a fixed-point number.",
    "Type.integer_word_length": (
        "The integer word length in bits of a fixed-point number."
    ),
    "ConnectorPaneTerminal.wiring_rule": (
        "Whether a caller must wire the terminal: required, recommended, optional, "
        "dynamic-dispatch or unknown."
    ),
    "ConnectorPaneTerminal.required": "True when a caller must wire the terminal.",
    "ConnectorPaneTerminal.default": (
        "The control's saved default value, as the JSON value of its type."
    ),
    "ConnectorPaneTerminal.starts_hidden": (
        "Whether the control is hidden on the front panel."
    ),
    "ConnectorPaneTerminal.block_diagram_uid": (
        "The control's terminal on the block diagram."
    ),
    "ConnectorPaneTerminal.front_panel_uid": (
        "The control or indicator on the front panel."
    ),
    "ConnectorPaneTerminal.control_class": (
        "The VI Server class of the control or indicator (Numeric, Boolean, Cluster), "
        "or the front-panel class the file stores when LabVIEW has no name for it."
    ),
    "ConnectorPaneTerminal.element_control_class": (
        "The same for the element of an array control."
    ),
    "ConnectorPaneTerminal.stored_class": (
        "The class name the file stores for the terminal."
    ),
    "Dependency.path": "The path the calling file stores for the dependency.",
    "Dependency.missing": "True when the file was not found.",
    "Dependency.found": (
        "The path where the file was found, when it is not where the stored path "
        "points."
    ),
    "Dependency.sha256": "The SHA-256 of the file, when asked for.",
    "Dependency.interface": "The dependency's own connector pane terminals (verbose).",
    "Dependency.pattern": (
        "The connector pane pattern the calling VI recorded for its calls."
    ),
    "Node.uid": "The node's unique id on the diagram.",
    "Node.occurrence": (
        "Which occurrence of the same function this is on the diagram, when the name "
        "repeats."
    ),
    "Node.primitive_id": (
        "NI's id of the function (its primResID). Written on a function only."
    ),
    "Node.options": (
        "The function's right-click options by their names, with their values. Written "
        "on a function only."
    ),
    "Node.script": (
        "The text of a Formula Node, an Expression Node or a free label. Written on "
        "those nodes only."
    ),
    "Node.label": "The node's label.",
    "Node.polymorphic": (
        "The polymorphic VI the call was placed from, by its qualified name. Written "
        "on a subVI call only."
    ),
    "Node.pattern": (
        "The connector pane pattern id of a call. Written on a subVI or Express VI "
        "call only."
    ),
    "Node.object_terminals": (
        "The positions of the terminals the node acts on. Written on a function, an "
        "Event Data or Event Filter Node and a border node."
    ),
    "Node.row_terminals": (
        "The positions of the terminals that are the node's rows. Written on a "
        "function, an Event Data or Event Filter Node and a border node."
    ),
    "Node.settings": (
        "The settings of the node's kind, by their names. Written on a function, "
        "Shared Variable, border node, Call Library Function Node and Express VI only."
    ),
    "Node.object_name": (
        "The class of the object a Property or Invoke Node works on. Written on those "
        "nodes only."
    ),
    "Node.object_method_id": (
        "The object-model id a Property or Invoke Node stores. Written on those nodes "
        "only."
    ),
    "Node.method_code": (
        "The code of the method an Invoke Node calls. Written on an Invoke Node only."
    ),
    "Node.method_name": (
        "The name of the method an Invoke Node calls. Written on an Invoke Node only."
    ),
    "Node.properties": (
        "The properties a Property Node reads or writes, one row each. Written on a "
        "Property Node only."
    ),
    "Node.global_vi": (
        "The Global VI a global variable node reads or writes, by its qualified name. "
        "Written on a global variable node only."
    ),
    "Node.access": (
        "Whether a global or Shared Variable node reads or writes the variable. "
        "Written on those nodes only."
    ),
    "Node.library": (
        "The project library a Shared Variable belongs to, by its qualified name. "
        "Written on a Shared Variable node only."
    ),
    "Node.reference": (
        "What a reference constant, a Local Variable or a node linked to a control "
        "refers to. Written on those nodes only."
    ),
    "NodeInput.net": "The wire's source, or null when the input is unwired.",
    "NodeInput.default": "What an unwired input holds.",
    "NodeInput.index": "The terminal's number on the node.",
    "NodeInput.inverted": "Whether the terminal's wire is inverted.",
    "NodeInput.hidden": "Whether the terminal is hidden on the node.",
    "NodeInput.path": (
        "For a Bundle or Unbundle By Name element, the cluster path to the element. "
        "Absent for any other terminal."
    ),
    "NodeOutput.read": "Whether a consumer reads this output.",
    "NodeTerminalSource.node": "The producing node's uid.",
    "NodeTerminalSource.terminal": "The producing terminal's name.",
    "NodeTerminalSource.index": "The producing terminal's number on its node.",
    "NodeTerminalSource.name": (
        "The name of the node the wire comes from, as the node's own entry writes it."
    ),
    "NodeTerminalSource.path": (
        "For a Bundle or Unbundle By Name element, the cluster path to the element. "
        "Absent for any other terminal."
    ),
    "NodeTerminalSource.description": (
        "The description typed into the wire. Absent when there is none."
    ),
    "StructureTerminalSource.structure": "The structure's uid.",
    "StructureTerminalSource.ordinal": (
        "Which terminal of that kind on the structure: 0 for the first. Absent for a "
        "kind the structure has one of."
    ),
    "StructureTerminalSource.back": (
        "Which earlier element of a stacked shift register: 0 is the register's own "
        "left terminal, 1 the one before it, and so on. Absent for 0."
    ),
    "StructureTerminalSource.structure_kind": (
        "The kind of the structure the wire comes from, in LabVIEW's word for it: "
        "case-structure, for-loop, flat-sequence and so on."
    ),
    "StructureTerminalSource.kind": (
        "Which border terminal of the structure this is, in the word of its terminal "
        "line: tunnel, shift-register, sequence-local, selector, N, P, i, condition, "
        "dynamic or timeout."
    ),
    "StructureTerminalSource.direction": (
        "Which way a tunnel or shift register faces: in for an input tunnel and a "
        "shift register's left terminal, out for an output tunnel and its right "
        "terminal. Written for those two words only."
    ),
    "StructureTerminalSource.description": (
        "The description typed into the wire. Absent when there is none."
    ),
    "Structure.condition": (
        "The wire driving a loop's condition terminal. Written on a for loop or while "
        "loop only; null when it is unwired."
    ),
    "Structure.outputs": (
        "The output tunnels, shift registers and sequence locals the frames drive."
    ),
    "Structure.terminals": "The structure's border terminals.",
    "Structure.settings": (
        "The settings of a case structure, for loop or while loop. Written on those "
        "structures only."
    ),
    "StructureBorder.depth": (
        "How many elements a shift register stacks. Written when more than 1."
    ),
    "StructureBorder.conditional": (
        "Whether a loop output tunnel is conditional. Written when it is."
    ),
    "StructureBorder.source": (
        "The wire that feeds the terminal from outside, or the default of an unwired "
        "one. Absent for a terminal with no outside source."
    ),
    "StructureBorder.hidden": (
        "Whether Visible Items hides the terminal. Written when it is hidden."
    ),
    "StructureBorder.mode": (
        "How a loop tunnel indexes: indexing or concatenating. Absent when indexing is "
        "disabled: a plain tunnel on an input, Last Value on an output."
    ),
    "StructureBorder.back": (
        "The initializers of a stacked shift register's extra left elements, in order. "
        "Absent for a terminal without any."
    ),
    "StructureBorder.frame": (
        "The frame a sequence local is written in, or the frame a Flat Sequence tunnel "
        "sits on, counted from 0. Absent for any other terminal."
    ),
    "Frame.matches": (
        "The values and ranges a case frame matches. Written on a case frame only."
    ),
    "Frame.is_default": (
        "Whether this is the case structure's default frame, or the Conditional "
        "Disable structure's frame with no condition. Written on a case or disable "
        "frame only."
    ),
    "Frame.displayed_label": (
        "The label text LabVIEW stored for an Event Structure frame. Written on an "
        "event frame only."
    ),
    "Frame.active": (
        "Whether a disable structure's frame is the enabled one. Written on a disable "
        "frame only."
    ),
    "Frame.error_case": (
        "Which case of an error cluster selector the frame is: no-error or error. "
        "Written on a case frame whose selector is an error cluster."
    ),
    "Frame.all_codes": (
        "Whether an error cluster selector's frame matches every error code. Written "
        "on a case frame only."
    ),
    "Frame.index": (
        "The frame's number, from 0. Written on a sequence or event frame only."
    ),
    "Frame.condition": (
        "A Conditional Disable structure's condition text. Written on a disable frame "
        "only; null for the default frame."
    ),
    "Frame.events": (
        "The events the frame handles, in the order the file lists them. Written on an "
        "event frame only."
    ),
    "Event.type_code": "The event's code as the file stores it.",
    "Event.reg_flags_other": "The registration flags this description does not name.",
    "Constant.uid": "The constant's unique id on the diagram.",
    "Constant.value": "The constant's value as the JSON value of its type.",
    "ConstantSource.constant": "The constant's uid.",
    "ConstantSource.value": "The constant's value as the JSON value of its type.",
    "ConstantSource.description": (
        "The description typed into the wire. Absent when there is none."
    ),
    "ControlSource.control": "The control's name.",
    "ControlSource.description": (
        "The description typed into the wire. Absent when there is none."
    ),
    "FeedbackSource.feedback": "The Feedback Node's uid.",
    "FeedbackSource.description": (
        "The description typed into the wire. Absent when there is none."
    ),
    "UnresolvedSource.unresolved": (
        "The name of the source node, which is not in this description."
    ),
    "UnresolvedSource.description": (
        "The description typed into the wire. Absent when there is none."
    ),
    "VIHealth.is_broken": "True when the VI cannot run.",
    "VIProperties.lv_version": "The LabVIEW version that saved the VI.",
    "SavedTag.value": (
        "The tag's value, a Variant, or null when lvkit does not decode it."
    ),
    "Variant.attributes": "The Variant's attributes, each a name and another Variant.",
    "DefaultValue.kind": (
        "Whether the default is a value of the type, a documented behavior, or "
        "unknown."
    ),
    "DefaultValue.behavior": "The documented behavior of the unwired input.",
    "LoopOutputTunnel.condition": (
        "The wire into the Boolean condition terminal of a conditional tunnel. Absent "
        "when the tunnel is not conditional or the terminal is unwired."
    ),
}

# The meaning of a key every definition that has it shares.
COMMON_DESCRIPTIONS: dict[str, str] = {
    "undecoded": (
        "The parts lvkit could not read, one entry each: path is where the part is "
        "(the names and numbers that lead to it inside the value this object holds, "
        "or the name of the key it belongs to; empty when the whole object could not "
        "be read) and reason says why. The part itself is null in the value. Absent "
        "when every part was read."
    ),
}

VI_ROOT: dict[str, str] = {
    "format": "The version of this JSON form.",
    "vi": "The VI's path from its project's folder.",
    "inputs": "The VI's front-panel controls that feed the block diagram.",
    "outputs": "The VI's front-panel indicators and the wire that drives each one.",
    "off_pane_outputs": "Wired indicators that are not on the connector pane.",
    "body": "The block diagram: its nodes, structures, Feedback Nodes and constants.",
    "components": (
        "Every subVI and function the VI uses, declared once with its terminals."
    ),
    "properties": (
        "The VI's properties: version, type, locking, Execution, Window and Toolbar."
    ),
    "health": "Whether the VI is broken and what breaks it.",
    "tags": "The tags the VI saves with its file.",
    "class_context": "The LabVIEW class the VI is a method of, or null.",
    "connector_pane": "The VI's connector pane: its pattern and each terminal.",
    "dependencies": "Verbose only: every file the VI uses, by the path the VI stores.",
    "language": "Verbose only: the VI's language code.",
    "description": "The VI's description text.",
    "text_encoding": "The text encoding the VI's strings were read with.",
    "panes": "The panes of the front panel that events name.",
    "front_panel_labels": "The free labels on the front panel.",
}

CTL_ROOT: dict[str, str] = {
    "format": "The version of this JSON form.",
    "typedef": (
        "The control: its file name and its path from its project's folder."
    ),
    "type": "The control's own type.",
    "uses": "The type definitions and classes the control uses, by the path it stores.",
    "owned_by": "The files that own the control, when it was loaded with an owner.",
    "status": (
        "Whether the control is a type definition, a strict type definition or "
        "neither."
    ),
    "default": "The control's saved value, as the JSON value of its type.",
    "undecoded": (
        "The parts of the saved value lvkit does not decode, each with its path and "
        "the reason."
    ),
}

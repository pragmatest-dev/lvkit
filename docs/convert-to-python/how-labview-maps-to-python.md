# How LabVIEW maps to Python

Use this to find your way around generated code. Each construct converts by the same rule every time. Anything that cannot be converted is a [gap](finish-the-gaps.md).

| In LabVIEW | In the Python |
|---|---|
| VI | A function |
| Connector pane | Keyword arguments in, one result object out, read by name |
| SubVI call | An `import` and a direct call |
| Library and project folders | Packages and modules |
| Class | A plain Python class |
| Cluster type definition | A `SimpleNamespace` subclass with the fields listed |
| Enum type definition | An `IntEnum` |
| Array | A `list` |
| Path | `pathlib.Path` |
| For Loop, While Loop | `for`, `while` |
| Case Structure | `if` or `match` |
| Queue | `queue.Queue` |
| Notifier | A `Notifier` class written into the package (`notifiers.py`) |
| Timestamp | A UTC `hightime.datetime` |
| Variant | A `Variant` object holding the value, its type and its attributes |
| Error cluster | `None` or a `LabVIEWError` |
| Front panel | Control and indicator information attached to the function as `.panel` |
| Read and Write Text File | `open(...)` with UTF-8 |
| Call Library Function Node | `ctypes` |

## A short example

The enum type definition `method--Enum.ctl`:

```python
class MethodEnum(IntEnum):
    """LabVIEW enum method--Enum.ctl."""
    setUp = 0
    testMethod = 1
    tearDown = 2
```

A cluster type definition:

```python
class TestStartedCluster(SimpleNamespace):
    """LabVIEW typedef testStarted--Cluster.ctl."""
    test: Any
    starttimestamp: hightime.datetime
```

A VI with a connector pane:

```python
@dataclass(frozen=True)
class GetLvclassNameFromDataStringResult:
    lvclass_name: str
    error_out: LabVIEWError | None

def get_lvclass_name_from_data_string(*, lvclass_data_string: str='', error_in: LabVIEWError | None=None) -> GetLvclassNameFromDataStringResult:
```

## Good to know

- **A VI with one output still returns a result object**, so every call reads the same way.
- **The front panel is not drawn.** `generate --panel` also writes a NiceGUI panel for each VI, which needs `pip install lvkit[panel]` to run. A control it has no widget for is a gap.
- **Text files are read and written as UTF-8**, whatever code page your LabVIEW used. Check files with characters outside ASCII.
- **To see which node a line came from**, add `--source-map`. See [generate](../reference/generate.md).

## Next

[Errors in generated code](errors-in-generated-code.md) · [What you get](what-you-get.md)

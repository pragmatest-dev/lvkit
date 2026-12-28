# Errors in generated code

Generated code treats an error wire as LabVIEW does: it is a value that goes along the wire. A VI with error terminals takes `error_in` and returns `error_out`. It is `None` for no error, or a `LabVIEWError` with `status`, `code`, `source` and `message`.

This is from the conversion of `Get LVClass Name from Data String.vi`, trimmed:

```python
    if error_in is not None and error_in.status:
        error_out_4 = error_in
    else:
        …
            try:
                flattened = lvclass_data_string.encode('latin-1')
                value = struct.unpack_from('>I', flattened)[0]
                rest_of_string = flattened[4:].decode('latin-1')
            except struct_error as exception:
                value = 0
                rest_of_string = ''
                error_out = LabVIEWError(code=116, source='Unflatten From String', message=str(exception) or '…')
            else:
                error_out = error_in
```

## The rules

- **An error in skips the node.** Its outputs take the default value of their type, and its error out is the incoming error.
- **A warning does not skip.** A warning is a `LabVIEWError` with `status` `False`.
- **A subVI receives the error** and decides what to do, as in LabVIEW.
- **A node that NI says runs despite an error, runs.** The first error wins.
- **Clear Errors is `LabVIEWError.clear(error)`.** The result is always `None`. The call names the error it clears, so you can see which step the next one waits for.
- **A structure is not skipped as a whole.** The nodes inside it are.
- **A Python failure becomes the node's error out**, as in the `except` above. The code is the LabVIEW code for that failure where LVKit's mapping names one, else 42, generic error.

## When error out is not wired

The VI's **automatic error handling** setting decides, as in LabVIEW:

| Setting | The generated code |
|---|---|
| On | Lets the failure be a Python exception, and raises a subVI's new error |
| Off | Drops the error and carries on with default outputs |

## Using it from your Python

Check the value; a VI with error terminals does not raise just because it failed.

```python
result = get_lvclass_name_from_data_string(lvclass_data_string=data)
if result.error_out is not None and result.error_out.status:
    raise result.error_out
```

`LabVIEWError` is an `Exception`, so you can raise it. It is defined in the package's `errors.py`.

## Good to know

- **A gap is not a LabVIEW error.** It raises `NotImplementedError` and no error wire catches it. See [Finish the gaps](finish-the-gaps.md).
- **Only the failures a node's mapping lists are caught.** Any other exception goes up as usual.

## Next

[How LabVIEW maps to Python](how-labview-maps-to-python.md) · [What you get](what-you-get.md)
